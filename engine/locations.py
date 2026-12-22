"""
locations.py - read the location files (NZ.xlsx, AU.xlsx, US.xlsx), check them, and load them into the
Supabase "locations" table.

    python engine/locations.py                      # = --report: check all files, write the report, show the
                                                     #   counts + flagged rows + 5 sample rows. Writes NOTHING to Supabase.
    python engine/locations.py --apply --countries NZ,AU
                                                     # really load (upsert on country,state,city,postcode:
                                                     #   running it again creates no duplicates)

Files are read where they are (data/locations/ first, else the main folder); they are never changed or moved.
Rules (engine/PLAN.md):
  - postcodes as text (AU/NZ 4 digits, US 5 digits: a number 800 becomes '0800')
  - state: AU / US = admin_code1 (ACT, TX); NZ = admin_name1 (Auckland), because NZ codes (E7 ...) mean nothing
  - skipped (not loaded, listed): US rows without a state (APO/FPO military post offices), US 'MH' (Marshall
    Islands), rows without usable coordinates, repeated (country, state, place, postcode) -> first row kept
  - flagged (loaded, but NOT used for the Overture download area): coord_flag
        outside_state  AU: outside overture_collector's STATE_EXTENT (+0.5 deg);
                       NZ / US: farther from the state's median point than max(3 x p95 distance, 200 km)
        shared_point   the same point is used by >= 20 rows of the file (placeholder)
        state_filled   NZ rows without a region: region taken from the nearest location that has one
"""

import argparse
import math
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime

import common as C

COUNTRIES = ["NZ", "AU", "US"]
NEED = ["country_code", "postal_code", "place_name", "admin_name1", "admin_code1", "admin_name2",
        "latitude", "longitude", "accuracy"]
PC_LEN = {"AU": 4, "NZ": 4, "US": 5}
SHARED_MIN = 20
NOT_US_STATES = {"MH": "Marshall Islands (not a US state)"}
BYTES_PER_ROW_EST = 700        # rough guess incl. geography column + 4 indexes (checked after the first load)
BBOX_EXCLUDE = ("outside_state", "shared_point")


def read_file(cc):
    import openpyxl
    path = C.location_file(cc)
    if not path:
        C.stop(f"{cc}.xlsx not found (looked in data/locations/ and the main folder)")
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    hdr = [str(h).strip() if h is not None else "" for h in next(it)]
    missing = [c for c in NEED if c not in hdr]
    if missing:
        wb.close()
        C.stop(f"{os.path.basename(path)}: columns {missing} not found. Columns in the file: {hdr}")
    rows = []
    for n, r in enumerate(it, start=2):
        d = dict(zip(hdr, r))
        d["_line"] = n
        rows.append(d)
    wb.close()
    return path, hdr, rows


def text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def postcode(v, cc):
    s = text(v)
    if s.isdigit() and len(s) < PC_LEN[cc]:
        s = s.zfill(PC_LEN[cc])
    return s


def build(cc):
    """-> (rows to load, skipped rows, file path). Each row: dict for the locations table + '_line', '_note'."""
    path, hdr, raw = read_file(cc)
    fname = os.path.basename(path)
    out, skipped = [], []
    for d in raw:
        lat, lng = d["latitude"], d["longitude"]
        try:
            lat, lng = float(lat), float(lng)
        except (TypeError, ValueError):
            skipped.append((d["_line"], text(d["postal_code"]), text(d["place_name"]), "coordinates not numbers"))
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
            skipped.append((d["_line"], text(d["postal_code"]), text(d["place_name"]), f"bad coordinates {lat},{lng}"))
            continue
        code = text(d["admin_code1"])
        if cc == "US" and not code:
            skipped.append((d["_line"], text(d["postal_code"]), text(d["place_name"]),
                            "no state (APO/FPO military post office)"))
            continue
        if cc == "US" and code in NOT_US_STATES:
            skipped.append((d["_line"], text(d["postal_code"]), text(d["place_name"]), NOT_US_STATES[code]))
            continue
        state = text(d["admin_name1"]) if cc == "NZ" else code
        acc = d["accuracy"]
        out.append({
            "country": cc, "state": state, "city": text(d["place_name"]), "postcode": postcode(d["postal_code"], cc),
            "district": text(d["admin_name2"]), "latitude": lat, "longitude": lng,
            "accuracy": int(acc) if isinstance(acc, (int, float)) else None,
            "coord_flag": "", "state_code": code, "source_file": fname, "_line": d["_line"], "_note": "",
        })

    # NZ (any country) rows without a state: nearest location that has one
    known = [r for r in out if r["state"]]
    for r in out:
        if not r["state"]:
            best = min(known, key=lambda k: C.km(r["latitude"], r["longitude"], k["latitude"], k["longitude"]))
            dist = C.km(r["latitude"], r["longitude"], best["latitude"], best["longitude"])
            r["state"], r["state_code"] = best["state"], best["state_code"]
            r["_flags"] = ["state_filled"]
            r["_note"] = f"region from nearest: {best['postcode']} {best['city']} ({dist:.1f} km)"

    # duplicates (country, state, place, postcode): keep the first
    seen, keep = {}, []
    for r in out:
        k = (r["country"], r["state"], r["city"].lower(), r["postcode"])
        if k in seen:
            f = seen[k]
            skipped.append((r["_line"], r["postcode"], r["city"],
                            f"duplicate of line {f['_line']} (kept that one: {f['latitude']},{f['longitude']}; "
                            f"this one {r['latitude']},{r['longitude']})"))
            continue
        seen[k] = r
        keep.append(r)
    out = keep

    # flags
    shared = Counter((r["latitude"], r["longitude"]) for r in out)
    by_state = defaultdict(list)
    for r in out:
        by_state[r["state"]].append(r)
    limits = {}
    if cc != "AU":
        for st, rs in by_state.items():
            mla = statistics.median(r["latitude"] for r in rs)
            mlo = statistics.median(r["longitude"] for r in rs)
            ds = sorted(C.km(mla, mlo, r["latitude"], r["longitude"]) for r in rs)
            p95 = ds[min(len(ds) - 1, int(0.95 * len(ds)))]
            limits[st] = (mla, mlo, max(3 * p95, 200.0))
    else:
        from overture_collector import STATE_EXTENT, EXTENT_SLACK
    for r in out:
        flags = r.pop("_flags", [])
        if cc == "AU":
            a, b, c, d = STATE_EXTENT[r["state"]]
            if not (a - EXTENT_SLACK <= r["latitude"] <= b + EXTENT_SLACK and
                    c - EXTENT_SLACK <= r["longitude"] <= d + EXTENT_SLACK):
                flags.append("outside_state")
        else:
            mla, mlo, lim = limits[r["state"]]
            dist = C.km(mla, mlo, r["latitude"], r["longitude"])
            if dist > lim:
                flags.append("outside_state")
                r["_note"] = (r["_note"] + "; " if r["_note"] else "") + f"{dist:.0f} km from state median (limit {lim:.0f})"
        n = shared[(r["latitude"], r["longitude"])]
        if n >= SHARED_MIN:
            flags.append("shared_point")
            r["_note"] = (r["_note"] + "; " if r["_note"] else "") + f"point used by {n} rows"
        r["coord_flag"] = ",".join(flags)
    return out, skipped, path


def db_row(r):
    return {k: v for k, v in r.items() if not k.startswith("_")}


def report(data, lines):
    def w(s=""):
        lines.append(s)
        C.say(s)
    for cc, (rows, skipped, path) in data.items():
        w("=" * 100)
        w(f"{cc}: {os.path.relpath(path, C.ROOT)}   to load {len(rows):,}   skipped {len(skipped):,}")
        w("=" * 100)
        st = Counter(r["state"] for r in rows)
        fl = defaultdict(Counter)
        for r in rows:
            for f in filter(None, r["coord_flag"].split(",")):
                fl[r["state"]][f] += 1
        w(f"  {'state':28} {'locations':>9}   flagged")
        for s, n in sorted(st.items()):
            extra = ", ".join(f"{k} {v}" for k, v in sorted(fl[s].items()))
            w(f"  {s:28} {n:>9,}   {extra}")
        w(f"  {'TOTAL':28} {len(rows):>9,}")
        tot = Counter(f for r in rows for f in filter(None, r["coord_flag"].split(",")))
        w(f"  flags in total: {dict(tot) or 'none'}")
        w("")
        flagged = [r for r in rows if r["coord_flag"]]
        w(f"  FLAGGED rows ({len(flagged)}; loaded, but not used for the Overture download area"
          f"{' except state_filled' if any('state_filled' in r['coord_flag'] for r in flagged) else ''}):")
        for r in flagged:
            w(f"    line {r['_line']:>6}  {r['postcode']:>6}  {r['city'][:30]:30} {r['state'][:20]:20} "
              f"{r['latitude']:>9.4f} {r['longitude']:>10.4f}  [{r['coord_flag']}] {r['_note']}")
        w("")
        w(f"  SKIPPED rows ({len(skipped)}; NOT loaded):")
        why = Counter(s[3].split(" (kept")[0] if s[3].startswith("duplicate") else s[3] for s in skipped)
        for k, v in why.most_common():
            w(f"    {v:>5} x {k}")
        for s in skipped:
            w(f"    line {s[0]:>6}  {s[1]:>6}  {s[2][:30]:30} {s[3]}")
        w("")


def samples(data):
    C.say("=" * 100)
    C.say("5 SAMPLE ROWS (exactly what would be sent to the locations table)")
    allrows = [r for cc in data for r in data[cc][0]]
    picks = []
    want = [lambda r: r["country"] == "NZ" and r["state"] == "Nelson",
            lambda r: r["country"] == "NZ" and "state_filled" in r["coord_flag"],
            lambda r: r["country"] == "AU" and r["state"] == "ACT" and r["postcode"] == "2601",
            lambda r: r["country"] == "AU" and r["state"] == "NT" and r["postcode"].startswith("08"),
            lambda r: r["country"] == "AU" and "outside_state" in r["coord_flag"]]
    for f in want:
        x = next((r for r in allrows if f(r)), None)
        if x:
            picks.append(x)
    for r in picks[:5]:
        C.say("   " + str(db_row(r)))


def main():
    ap = argparse.ArgumentParser(description="Check and load location files into the locations table.")
    ap.add_argument("--apply", action="store_true", help="really write to Supabase (default: report only)")
    ap.add_argument("--countries", default="", help="comma list, e.g. NZ,AU (needed with --apply)")
    a = ap.parse_args()
    C.utf8_console()

    countries = [c.strip().upper() for c in a.countries.split(",") if c.strip()] or COUNTRIES
    bad = [c for c in countries if c not in COUNTRIES]
    if bad:
        C.stop(f"unknown country {bad}; choose from {COUNTRIES}")
    if a.apply and not a.countries:
        C.stop("--apply needs --countries, e.g. --countries NZ,AU")

    C.say(f"MODE: {'APPLY (writes to the locations table)' if a.apply else 'REPORT (writes nothing to Supabase)'}")
    data = {cc: build(cc) for cc in countries}
    lines = [f"locations check  {datetime.now().isoformat(timespec='seconds')}  countries {countries}", ""]
    report(data, lines)

    if not a.apply:
        samples(data)
        os.makedirs(C.REPORTS, exist_ok=True)
        out = C.free_name(os.path.join(C.REPORTS, "locations_check.txt"))
        with open(out, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        C.say("")
        C.say(f"report written: {os.path.relpath(out, C.ROOT)}")
        C.say("REPORT finished: nothing was written to Supabase.")
        return

    # ------------------------------------------------------------------------------------------ APPLY
    rows = [db_row(r) for cc in countries for r in data[cc][0]]
    db = C.connect()
    size0 = C.db_size_mb(db)
    before = {cc: db.count("locations", {"country": f"eq.{cc}"}) for cc in countries}
    new_est = sum(len(data[cc][0]) - (before[cc] or 0) for cc in countries)
    est = size0 + max(0, new_est) * BYTES_PER_ROW_EST / 1e6
    C.say(f"database size before: {size0} MB; locations already there: {before}")
    C.say(f"estimate after: {est:.1f} MB (limit {C.SIZE_LIMIT_MB:.0f} MB)")
    if est > C.SIZE_LIMIT_MB:
        C.stop(f"REFUSED: the load would take the database to about {est:.1f} MB, above {C.SIZE_LIMIT_MB:.0f} MB")
    batch = L_BATCH = 500
    n = math.ceil(len(rows) / batch)
    t0 = time.time()
    for i in range(n):
        part = rows[i * batch:(i + 1) * batch]
        db.upsert("locations", part, "country,state,city,postcode", f"locations batch {i + 1}/{n}")
        C.say(f"   locations: batch {i + 1}/{n} ({min((i + 1) * L_BATCH, len(rows)):,}/{len(rows):,}) {time.time() - t0:.0f}s")
    C.say("")
    C.say("VERIFY")
    ok = True
    for cc in countries:
        got = db.count("locations", {"country": f"eq.{cc}"})
        want = len(data[cc][0])
        ok &= got == want
        C.say(f"   {cc}: database {got:,}   file (after skips) {want:,}   {'OK' if got == want else 'DIFFERENT'}")
    size1 = C.db_size_mb(db)
    C.say(f"database size: before {size0} MB -> after {size1} MB (limit {C.SIZE_LIMIT_MB:.0f} MB)")
    C.say("ALL COUNTS MATCH" if ok else "SOME COUNTS DIFFER - see above")


if __name__ == "__main__":
    main()
