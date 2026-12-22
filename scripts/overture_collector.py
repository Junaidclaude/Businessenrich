"""
overture_collector.py - collect ALL Overture places (every category) for one Australian state and save them
locally, ready to load into Supabase later. Nothing is uploaded anywhere.

Usage (from D:\\scrping):
    python scripts\\overture_collector.py --state ACT --dry-run      # list tiles, estimated time, disk, release; no download
    python overture_collector.py --state ACT                # download missing tiles, then process
    python overture_collector.py --state ACT --process-only # only process tiles already downloaded
    options: --release 2026-12-16.0  (default: latest, asked from overturemaps)
             --max-tile-w 3.5 --max-tile-h 2.5  (degrees; big tiles, because every download call has ~3 min startup)

Steps
  1. State bbox from au_postcodes.csv: min/max lat/lng of the state's postcodes + 0.25 degree margin.
     Bad coordinates (not numbers, 0, outside Australia, or far outside the state's known extent) are ignored and listed.
  2. Tiles: the bbox is cut into as few tiles as possible (each at most max-tile-w x max-tile-h degrees).
  3. Download: one call at a time,
        python -m overturemaps download --bbox=W,S,E,N -f geoparquet --type=place -r <release> -o <tile>
     into overture_tiles/<release>/<STATE>/. A finished tile gets a .done.json file and is never downloaded again.
     A tile is written as *.partial.parquet first and renamed only after the call succeeded.
  4. Process (DuckDB on local files only; no httpfs / spatial extensions):
     - duplicate ids across tile borders: one copy kept (highest version)
     - in_state = address country AU and address state = --state (AU-ACT -> ACT; when the region is missing or
       unknown: a state code in the postcode field ('ACT 2600'), else the postcode, else the suburb name is looked
       up in au_postcodes.csv - only when it belongs to exactly one state). Records outside the state are NOT deleted: they go
       to the *_not_in_state.parquet file with the reason.
     - is_business_like from the Overture category's own flag in category_mapping_4.csv (build_categories.py
       rule), with your business-flag overrides from category_overrides.csv; final_category_id from the same CSV
       (categories missing there use their nearest mapped parent in the hierarchy). Only flags, never deletes.
     - cleaned contact fields, real_source (the sources entry that is not "Overture"), lat/lng from bbox midpoint.
  5. Output in overture_state_output/: <STATE> master parquet, not-in-state parquet, preview CSV (first 1,000 rows,
     utf-8-sig) and run_info JSON. Existing files are never overwritten (_2, _3 ... is used).

Read-only on: au_postcodes.csv, category_mapping_4.csv, category_overrides.csv.
"""

import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from urllib.parse import urlsplit

# HERE = the project folder (the folder above scripts/); all paths are relative to it (docs/MOVES.md).
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTCODES_CSV = os.path.join(HERE, "au_postcodes.csv")   # stays next to maps_scraper_full.py
MAPPING_CSV = os.path.join(HERE, "data", "categories", "category_mapping_4.csv")
OVERRIDES_CSV = os.path.join(HERE, "data", "categories", "category_overrides.csv")
TILES_DIR = os.path.join(HERE, "data", "overture", "overture_tiles")
OUT_DIR = os.path.join(HERE, "data", "overture", "overture_state_output")

MARGIN_DEG = 0.25
STARTUP_MIN = 3.0            # observed: each download call needs ~3 minutes before data flows
MIN_FREE_GB = 5.0            # always keep this much free
GB_PER_SQ_DEG_UPPER = 0.12   # rough upper guess of tile size on disk (64 MB for a 3.5 x 2.5 tile + room)

STATES = ["ACT", "NSW", "VIC", "QLD", "SA", "WA", "TAS", "NT"]
STATE_NAMES = {
    "australian capital territory": "ACT", "new south wales": "NSW", "victoria": "VIC", "queensland": "QLD",
    "south australia": "SA", "western australia": "WA", "tasmania": "TAS", "northern territory": "NT",
}
# Rough known extent of each state (lat_min, lat_max, lng_min, lng_max). A postcode point more than
# EXTENT_SLACK degrees outside its own state's extent is treated as a bad coordinate (listed, not used).
STATE_EXTENT = {
    "ACT": (-35.93, -35.12, 148.76, 149.40),
    "NSW": (-37.51, -28.16, 140.99, 153.64),
    "VIC": (-39.16, -33.98, 140.96, 149.98),
    "QLD": (-29.18, -9.14, 137.99, 153.55),
    "SA": (-38.06, -25.99, 129.00, 141.00),
    "WA": (-35.13, -13.69, 112.92, 129.00),
    "TAS": (-43.65, -39.20, 143.80, 148.50),
    "NT": (-26.00, -10.90, 129.00, 138.00),
}
EXTENT_SLACK = 0.5

# Social / directory / booking / link domains: never a business's own website
# (analyze_places.py EXCLUDED_WEBSITE_DOMAINS + the collector's shared domains).
EXCLUDED_WEBSITE_DOMAINS = sorted(set([
    "facebook.com", "fb.com", "fb.me", "m.me", "instagram.com", "wikipedia.org", "wikimedia.org",
    "linkedin.com", "twitter.com", "x.com", "youtube.com", "youtu.be", "tiktok.com",
    "pinterest.com", "pinterest.com.au", "snapchat.com", "threads.net", "whatsapp.com", "wa.me",
    "t.me", "google.com", "google.com.au", "goo.gl", "g.page", "business.site", "linktr.ee",
    "bit.ly", "yelp.com", "yelp.com.au", "tripadvisor.com", "tripadvisor.com.au",
    "foursquare.com", "yellowpages.com.au", "truelocal.com.au", "localsearch.com.au",
    "hotfrog.com.au", "startlocal.com.au", "healthengine.com.au", "hotdoc.com.au",
    "booking.com", "airbnb.com", "airbnb.com.au", "ubereats.com", "menulog.com.au",
    "doordash.com", "apple.com", "yalwa.com.au", "au.localize123.com",
    "oneflare.com.au", "hipages.com.au", "serviceseeking.com.au", "airtasker.com", "womo.com.au",
    "gumtree.com.au", "realestate.com.au", "domain.com.au", "healthshare.com.au", "psychologytoday.com",
    "healthdirect.gov.au", "calendly.com", "fresha.com", "mindbodyonline.com", "gettimely.com",
    "squareup.com", "opentable.com", "opentable.com.au", "quandoo.com.au",
]))

# Columns (and struct fields) this script reads; checked against the real downloaded schema.
REQUIRED_SCHEMA = {
    "id": [], "names": ["primary"], "taxonomy": ["primary", "hierarchy"], "basic_category": [],
    "operating_status": [], "confidence": [], "websites": [], "emails": [], "phones": [], "socials": [],
    "addresses": ["freeform", "locality", "postcode", "region", "country"],
    "sources": ["property", "dataset", "license", "record_id", "update_time"],
    "bbox": ["xmin", "ymin", "xmax", "ymax"], "version": [],
}

LIST_COLS = ["category_hierarchy_list", "other_websites", "websites_raw", "other_phones", "other_emails",
             "socials", "other_sources"]


def say(text=""):
    print(text, flush=True)


def stop(msg):
    say("")
    say("STOPPED: " + msg)
    sys.exit(1)


# ---------------------------------------------------------------------------------------------- postcodes / bbox
def load_postcodes():
    good = defaultdict(list)       # state -> [(lat, lng)]
    bad = []                       # rows not used, with reason
    pc_states = defaultdict(set)   # postcode -> {state}
    place_states = defaultdict(set)  # suburb name (lower case) -> {state}
    with open(POSTCODES_CSV, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        need = {"postcode", "state_code", "latitude", "longitude"}
        if not need <= set(reader.fieldnames or []):
            stop(f"au_postcodes.csv is missing columns {sorted(need - set(reader.fieldnames or []))}; "
                 f"found {reader.fieldnames}")
        for r in reader:
            st = (r["state_code"] or "").strip().upper()
            pc = (r["postcode"] or "").strip()
            if pc and st in STATES:
                pc_states[pc.zfill(4)].add(st)
            if (r.get("place_name") or "").strip() and st in STATES:
                place_states[r["place_name"].strip().lower()].add(st)
            label = f"{pc} {r.get('place_name', '')} ({st}) lat={r['latitude']} lng={r['longitude']}"
            try:
                lat, lng = float(r["latitude"]), float(r["longitude"])
            except (TypeError, ValueError):
                bad.append((st, label, "not a number"))
                continue
            if st not in STATES:
                bad.append((st, label, "unknown state code"))
            elif lat == 0 or lng == 0 or not (-44.5 <= lat <= -9.0 and 112.0 <= lng <= 154.5):
                bad.append((st, label, "outside mainland Australia / Tasmania"))
            else:
                a, b, c, d = STATE_EXTENT[st]
                if not (a - EXTENT_SLACK <= lat <= b + EXTENT_SLACK and c - EXTENT_SLACK <= lng <= d + EXTENT_SLACK):
                    bad.append((st, label, f"far outside {st}'s known extent"))
                else:
                    good[st].append((lat, lng))
    return good, bad, pc_states, place_states


def state_bbox(points):
    lats = [p[0] for p in points]
    lngs = [p[1] for p in points]
    return (round(min(lngs) - MARGIN_DEG, 4), round(min(lats) - MARGIN_DEG, 4),
            round(max(lngs) + MARGIN_DEG, 4), round(max(lats) + MARGIN_DEG, 4))   # W, S, E, N


def make_tiles(bbox, max_w, max_h):
    w, s, e, n = bbox
    nx = max(1, math.ceil((e - w) / max_w - 1e-9))
    ny = max(1, math.ceil((n - s) / max_h - 1e-9))
    dx, dy = (e - w) / nx, (n - s) / ny
    tiles = []
    for j in range(ny):
        for i in range(nx):
            tiles.append((round(w + i * dx, 4), round(s + j * dy, 4),
                          round(w + (i + 1) * dx, 4) if i < nx - 1 else e,
                          round(s + (j + 1) * dy, 4) if j < ny - 1 else n))
    return tiles, nx, ny


def tile_name(t):
    return "tile_{:.4f}_{:.4f}_{:.4f}_{:.4f}".format(*t)


def estimate_minutes(tiles):
    lo = hi = 0.0
    for w, s, e, n in tiles:
        area = (e - w) * (n - s)
        data = 10.0 * area / (3.5 * 2.5)     # 3.5 x 2.5 deg took ~13 min in total (~10 min of data)
        lo += STARTUP_MIN + 0.5 * data
        hi += STARTUP_MIN + 2.0 * data
    return lo, hi


# ---------------------------------------------------------------------------------------------- release / disk
def latest_release():
    cmd = [sys.executable, "-m", "overturemaps", "releases", "latest"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    except Exception as e:  # noqa: BLE001
        stop(f"could not ask for the latest release: {type(e).__name__}: {e}")
    found = re.findall(r"\d{4}-\d{2}-\d{2}\.\d+", p.stdout or "")
    if p.returncode != 0 or not found:
        stop("could not read the latest release.\ncommand: " + " ".join(cmd) +
             f"\nexit code: {p.returncode}\n--- stdout ---\n{p.stdout}\n--- stderr ---\n{p.stderr}")
    return found[-1]


def free_gb(path):
    return shutil.disk_usage(path).free / 1e9


# ---------------------------------------------------------------------------------------------- download
def download_tile(t, release, tdir, log_path):
    final = os.path.join(tdir, tile_name(t) + ".parquet")
    partial = os.path.join(tdir, tile_name(t) + ".partial.parquet")
    done = os.path.join(tdir, tile_name(t) + ".done.json")
    cmd = [sys.executable, "-m", "overturemaps", "download", "--bbox={},{},{},{}".format(*t),
           "-f", "geoparquet", "--type=place", "-r", release, "-o", partial]
    show = "python -m overturemaps download --bbox={},{},{},{} -f geoparquet --type=place -r {} -o {}".format(
        *t, release, os.path.relpath(partial, HERE))
    say(f"  command: {show}")
    t0 = time.time()
    lines = []
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n=== {datetime.now().isoformat(timespec='seconds')}  {show}\n")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", cwd=HERE)
        for line in p.stdout:
            lines.append(line.rstrip("\n"))
            log.write(line)
            say("    | " + line.rstrip("\n")[:200])
        rc = p.wait()
        log.write(f"=== exit code {rc}, {time.time() - t0:.0f} s\n")
    secs = time.time() - t0
    if rc != 0:
        stop(f"download failed (exit code {rc}) for tile {t}.\nFull output:\n" + "\n".join(lines) +
             f"\n(log: {log_path}; the partial file, if any, is re-written on the next run)")
    records = 0
    size = 0
    if os.path.exists(partial):
        import duckdb
        records = duckdb.connect().execute(
            "SELECT count(*) FROM read_parquet(?)", [partial.replace("\\", "/")]).fetchone()[0]
        size = os.path.getsize(partial)
        os.replace(partial, final)
        if os.path.exists(partial + ".state"):
            os.replace(partial + ".state", final + ".state")
    else:
        say("  (no file written: Overture has no places in this tile)")
    with open(done, "w", encoding="utf-8") as fh:
        json.dump({"tile": t, "release": release, "records": records, "bytes": size,
                   "seconds": round(secs), "file": os.path.basename(final) if records or size else "",
                   "command": show, "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                  fh, indent=2)
    say(f"  done: {records:,} records, {size / 1e6:.1f} MB, {secs / 60:.1f} min")


# ---------------------------------------------------------------------------------------------- categories
def load_categories():
    if not os.path.exists(MAPPING_CSV):
        stop(f"{os.path.basename(MAPPING_CSV)} not found")
    cat = {}
    with open(MAPPING_CSV, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        need = {"source", "source_category", "final_id", "final_name", "final_is_business_like",
                "source_is_business_like"}
        if not need <= set(reader.fieldnames or []):
            stop(f"{os.path.basename(MAPPING_CSV)} is missing columns {sorted(need - set(reader.fieldnames or []))}")
        for r in reader:
            if r["source"] == "overture":
                cat[r["source_category"]] = r
    flag_over = {}
    if os.path.exists(OVERRIDES_CSV):
        with open(OVERRIDES_CSV, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                fid = (r.get("final_id") or "").strip()
                val = (r.get("is_business_like") or "").strip().lower()
                if fid and val:
                    flag_over[fid] = val in ("true", "1", "yes", "y")
    return cat, flag_over


def tf(v):
    return {"True": True, "False": False}.get(str(v), None)


# ---------------------------------------------------------------------------------------------- cleaning helpers
def norm_domain(url):
    d = str(url or "").strip().lower()
    d = re.sub(r"^[a-z][a-z0-9+.-]*://", "", d)
    d = re.sub(r"^www\.", "", d)
    d = re.split(r"[/?#]", d, maxsplit=1)[0].split(":", 1)[0]
    return d.strip(".")


def is_excluded(domain):
    return any(domain == x or domain.endswith("." + x) for x in EXCLUDED_WEBSITE_DOMAINS)


def home_url(url):
    u = str(url).strip()
    if not re.match(r"^[a-z][a-z0-9+.-]*://", u, re.I):
        u = "http://" + u
    parts = urlsplit(u)
    host = (parts.hostname or "").lower()
    return f"{(parts.scheme or 'http').lower()}://{host}" if host else ""


def norm_state(region):
    r = str(region or "").strip()
    if not r:
        return ""
    up = r.upper()
    if up.startswith("AU-"):
        up = up[3:]
    if up in STATES:
        return up
    return STATE_NAMES.get(r.lower(), "")


def clean_row(r, ctx):
    (rid, name, category, hierarchy, basic_category, operating_status, confidence, websites, emails, phones,
     socials, addresses, sources, lat, lng, version) = r
    target, pc_states, cat, flag_over = ctx["state"], ctx["pc_states"], ctx["cat"], ctx["flag_over"]

    # address: first AU address, else first address
    addr = None
    for a in addresses or []:
        if a and (a.get("country") or "").upper() == "AU":
            addr = a
            break
    if addr is None and addresses:
        addr = addresses[0]
    addr = addr or {}
    country = (addr.get("country") or "").upper()
    state_raw = addr.get("region") or ""
    postcode_raw = (addr.get("postcode") or "").strip()
    pm = re.search(r"(?<!\d)(\d{3,4})(?!\d)", postcode_raw)     # 'ACT 2600' -> '2600'
    postcode = pm.group(1).zfill(4) if pm else postcode_raw
    state = norm_state(state_raw)
    state_source = "region" if state else ""
    if not state:   # a state code written inside the postcode field, e.g. 'ACT 2600'
        for word in re.findall(r"[A-Za-z]+", postcode_raw):
            if norm_state(word):
                state, state_source = norm_state(word), "postcode_text"
                break
    if not state and pm:
        sts = pc_states.get(postcode, set())
        if len(sts) == 1:
            state, state_source = next(iter(sts)), "postcode"
    if not state and (addr.get("locality") or "").strip():
        sts = ctx["place_states"].get(addr["locality"].strip().lower(), set())
        if len(sts) == 1:
            state, state_source = next(iter(sts)), "locality"
    if not addresses:
        reason = "no_address"
    elif country != "AU":
        reason = f"not_au:{country or 'blank'}"
    elif not state:
        reason = "state_unknown"
    elif state != target:
        reason = f"other_state:{state}"
    else:
        reason = ""

    # websites
    home, home_domain, social_dir = "", "", ""
    other_sites = []
    for w in websites or []:
        d = norm_domain(w)
        if not d:
            continue
        if is_excluded(d):
            if not social_dir:
                social_dir = w
        elif not home:
            home, home_domain = home_url(w), d
        else:
            other_sites.append(w)

    # phones / emails
    phones = [p for p in (phones or []) if p and str(p).strip()]
    phone = phones[0].strip() if phones else ""
    digits = re.sub(r"\D", "", phone)
    seen, mails = set(), []
    for e in emails or []:
        e = str(e or "").strip().lower()
        if e and e not in seen:
            seen.add(e)
            mails.append(e)

    # sources: the real one is the entry that is not Overture's own confidence calculation
    real = [s for s in (sources or []) if s and (s.get("dataset") or "").lower() != "overture"]
    main = next((s for s in real if (s.get("property") or "") == ""), real[0] if real else {})
    others = sorted({s.get("dataset") or "" for s in real if s is not main} - {""})

    # categories
    m, final_match = None, ""
    if category and category in cat:
        m, final_match = cat[category], "direct"
    elif hierarchy:
        for anc in reversed(list(hierarchy)[:-1] if hierarchy[-1] == category else list(hierarchy)):
            if anc in cat:
                m, final_match = cat[anc], f"via_parent:{anc}"
                break
    if not category:
        biz, biz_reason = None, "no category"
    elif m is None:
        biz, biz_reason = None, "category not in category_mapping_4.csv"
    else:
        biz = tf(m["source_is_business_like"])
        biz_reason = "overture category rule (build_categories.py)"
        if m["final_id"] in flag_over:
            biz = flag_over[m["final_id"]]
            biz_reason = f"your override for {m['final_id']} (category_overrides.csv)"
        elif final_match != "direct":
            biz_reason += f" via parent {final_match.split(':', 1)[1]}"

    return {
        "id": rid, "name": name or "", "category": category or "",
        "category_hierarchy": " > ".join(hierarchy or []), "category_hierarchy_list": list(hierarchy or []),
        "basic_category": basic_category or "", "operating_status": operating_status or "",
        "is_business_like": biz, "business_flag_reason": biz_reason,
        "final_category_id": m["final_id"] if m else "", "final_category_name": m["final_name"] if m else "",
        "final_category_match": final_match,
        "website_home_url": home, "website_domain": home_domain, "other_websites": other_sites,
        "social_or_directory_url": social_dir, "websites_raw": [w for w in (websites or []) if w],
        "phone": phone, "phone_digits_last9": digits[-9:] if len(digits) >= 9 else "", "other_phones": phones[1:],
        "email": mails[0] if mails else "", "other_emails": mails[1:],
        "socials": [s for s in (socials or []) if s],
        "address_freeform": addr.get("freeform") or "", "locality": addr.get("locality") or "",
        "postcode": postcode, "state": state, "state_raw": state_raw, "state_source": state_source,
        "country": country, "in_state": reason == "", "scope_reason": reason,
        "lat": lat, "lng": lng, "confidence": confidence,
        "real_source": main.get("dataset") or "", "real_source_record_id": main.get("record_id") or "",
        "real_source_update_time": main.get("update_time") or "", "real_source_license": main.get("license") or "",
        "other_sources": others, "overture_version": version,
        "overture_release": ctx["release"], "collected_at": ctx["collected_at"],
    }


def arrow_schema():
    import pyarrow as pa
    s, b, f, i, ls = pa.string(), pa.bool_(), pa.float64(), pa.int32(), pa.list_(pa.string())
    cols = [("id", s), ("name", s), ("category", s), ("category_hierarchy", s), ("category_hierarchy_list", ls),
            ("basic_category", s), ("operating_status", s), ("is_business_like", b), ("business_flag_reason", s),
            ("final_category_id", s), ("final_category_name", s), ("final_category_match", s),
            ("website_home_url", s), ("website_domain", s), ("other_websites", ls), ("social_or_directory_url", s),
            ("websites_raw", ls), ("phone", s), ("phone_digits_last9", s), ("other_phones", ls), ("email", s),
            ("other_emails", ls), ("socials", ls), ("address_freeform", s), ("locality", s), ("postcode", s),
            ("state", s), ("state_raw", s), ("state_source", s), ("country", s), ("in_state", b),
            ("scope_reason", s), ("lat", f), ("lng", f), ("confidence", f), ("real_source", s),
            ("real_source_record_id", s), ("real_source_update_time", s), ("real_source_license", s),
            ("other_sources", ls), ("overture_version", i), ("overture_release", s), ("collected_at", s)]
    return pa.schema(cols)


def out_paths(state, release):
    base = f"overture_{state}_{release}"
    n = 1
    while True:
        sfx = "" if n == 1 else f"_{n}"
        p = {"master": os.path.join(OUT_DIR, f"{base}{sfx}.parquet"),
             "other": os.path.join(OUT_DIR, f"{base}{sfx}_not_in_state.parquet"),
             "preview": os.path.join(OUT_DIR, f"{base}{sfx}_preview.csv"),
             "info": os.path.join(OUT_DIR, f"{base}{sfx}_run_info.json")}
        if not any(os.path.exists(x) for x in p.values()):
            return p
        n += 1


def pct(a, b):
    return f"{100.0 * a / b:.1f}%" if b else "n/a"


# ---------------------------------------------------------------------------------------------- process
def check_schema(con, files):
    desc = con.execute("DESCRIBE SELECT * FROM read_parquet(?, union_by_name=true)", [files]).fetchall()
    types = {r[0]: r[1] for r in desc}
    problems = []
    for col, fields in REQUIRED_SCHEMA.items():
        if col not in types:
            problems.append(f"column '{col}' missing")
            continue
        for fld in fields:
            if not re.search(r'(^|[(, ])"?' + re.escape(fld) + r'"? ', types[col]):
                problems.append(f"field '{col}.{fld}' missing")
    if problems:
        stop("the downloaded data does not have the expected schema:\n  " + "\n  ".join(problems) +
             "\nColumns found:\n  " + "\n  ".join(f"{k}: {v[:150]}" for k, v in types.items()))


def process(state, release, tiles_done, bbox, tiles, cmd_line, bad_coords, pc_states, place_states, t_download):
    import duckdb
    import pyarrow as pa
    import pyarrow.parquet as pq

    files = [d["path"].replace("\\", "/") for d in tiles_done if d["path"]]
    os.makedirs(OUT_DIR, exist_ok=True)
    paths = out_paths(state, release)
    cat, flag_over = load_categories()
    ctx = {"state": state, "pc_states": pc_states, "place_states": place_states, "cat": cat, "flag_over": flag_over, "release": release,
           "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    schema = arrow_schema()
    stats = {"tiles_records_total": 0, "unique_ids": 0, "duplicates_removed": 0}
    in_c, out_c = Counter(), Counter()
    counts = Counter()
    by_source, unmapped, reasons = Counter(), Counter(), Counter()

    if not files:
        say("No tile has any records - nothing to process.")
    con = duckdb.connect()
    w_master = w_other = None
    preview = []
    if files:
        check_schema(con, files)
        stats["tiles_records_total"] = con.execute(
            "SELECT count(*) FROM read_parquet(?, union_by_name=true)", [files]).fetchone()[0]
        sql = """
            SELECT id, names."primary", taxonomy."primary", taxonomy.hierarchy, basic_category, operating_status,
                   confidence, websites, emails, phones, socials, addresses, sources,
                   (bbox.ymin + bbox.ymax) / 2, (bbox.xmin + bbox.xmax) / 2, version
            FROM read_parquet(?, union_by_name=true)
            QUALIFY row_number() OVER (PARTITION BY id ORDER BY version DESC NULLS LAST) = 1
            ORDER BY id"""
        cur = con.execute(sql, [files])
        w_master = pq.ParquetWriter(paths["master"], schema)
        w_other = pq.ParquetWriter(paths["other"], schema)
        while True:
            batch = cur.fetchmany(20000)
            if not batch:
                break
            rows_in, rows_out = [], []
            for r in batch:
                c = clean_row(r, ctx)
                stats["unique_ids"] += 1
                if c["in_state"]:
                    rows_in.append(c)
                    counts["total"] += 1
                    counts["biz_" + {True: "yes", False: "no", None: "unknown"}[c["is_business_like"]]] += 1
                    counts["website"] += bool(c["website_home_url"])
                    counts["phone"] += bool(c["phone"])
                    counts["email"] += bool(c["email"])
                    counts["social_or_directory_only"] += bool(c["social_or_directory_url"] and not c["website_home_url"])
                    counts["state_from_postcode"] += c["state_source"] in ("postcode", "postcode_text")
                    counts["state_from_locality"] += c["state_source"] == "locality"
                    by_source[c["real_source"] or "(none)"] += 1
                    if c["category"] and c["final_category_match"] != "direct":
                        unmapped[c["category"]] += 1
                    if len(preview) < 1000:
                        preview.append(c)
                else:
                    rows_out.append(c)
                    reasons[c["scope_reason"].split(":")[0] if not c["scope_reason"].startswith("other_state")
                            else c["scope_reason"]] += 1
            if rows_in:
                w_master.write_table(pa.Table.from_pylist(rows_in, schema=schema))
            if rows_out:
                w_other.write_table(pa.Table.from_pylist(rows_out, schema=schema))
        w_master.close()
        w_other.close()
        stats["duplicates_removed"] = stats["tiles_records_total"] - stats["unique_ids"]

    # preview CSV
    with open(paths["preview"], "w", encoding="utf-8-sig", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=[n for n in schema.names])
        wr.writeheader()
        for c in preview:
            wr.writerow({k: (" | ".join(v) if k in LIST_COLS else ("" if v is None else v)) for k, v in c.items()})

    total = counts["total"]
    summary = {
        "total_in_state": total,
        "business_like_true": counts["biz_yes"], "business_like_false": counts["biz_no"],
        "business_like_unknown": counts["biz_unknown"],
        "with_website": counts["website"], "with_website_pct": pct(counts["website"], total),
        "with_phone": counts["phone"], "with_phone_pct": pct(counts["phone"], total),
        "with_email": counts["email"], "with_email_pct": pct(counts["email"], total),
        "only_social_or_directory_link": counts["social_or_directory_only"],
        "state_taken_from_postcode": counts["state_from_postcode"],
        "state_taken_from_locality": counts["state_from_locality"],
        "by_real_source": dict(by_source.most_common()),
        "not_in_state_by_reason": dict(reasons.most_common()),
        "categories_not_directly_in_mapping": dict(unmapped.most_common(30)),
    }
    info = {
        "script": "overture_collector.py", "command": cmd_line, "state": state, "overture_release": release,
        "category_mapping": os.path.basename(MAPPING_CSV),
        "category_mapping_taxonomy": "2026-09-23.0 (build_categories.py)",
        "bbox_W_S_E_N": bbox, "margin_deg": MARGIN_DEG, "tiles": tiles_done, "tile_count": len(tiles),
        "download_minutes_this_run": round(t_download / 60, 1),
        "records": stats, "summary": summary,
        "bad_postcode_coordinates_ignored": [f"{s}: {lbl} -> {why}" for s, lbl, why in bad_coords],
        "outputs": {k: os.path.relpath(v, HERE) for k, v in paths.items()},
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    with open(paths["info"], "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=2, ensure_ascii=False)

    say("")
    say("=" * 70)
    say(f"SUMMARY  {state}  (Overture release {release})")
    say("=" * 70)
    say(f"Records in tiles (with border duplicates) {stats['tiles_records_total']:>10,}")
    say(f"Duplicate ids removed                     {stats['duplicates_removed']:>10,}")
    say(f"Unique records                            {stats['unique_ids']:>10,}")
    say(f"  not in {state} (kept in *_not_in_state)  {stats['unique_ids'] - total:>10,}   {dict(reasons.most_common(6))}")
    say(f"TOTAL in {state}                           {total:>10,}")
    say(f"  business-like  yes / no / unknown       {counts['biz_yes']:,} / {counts['biz_no']:,} / {counts['biz_unknown']:,}")
    say(f"  with own website                        {counts['website']:>10,}  {pct(counts['website'], total)}")
    say(f"  with phone                              {counts['phone']:>10,}  {pct(counts['phone'], total)}")
    say(f"  with email                              {counts['email']:>10,}  {pct(counts['email'], total)}")
    say(f"  only a social / directory link          {counts['social_or_directory_only']:>10,}")
    say(f"  state taken from postcode               {counts['state_from_postcode']:>10,}")
    say(f"  state taken from suburb name            {counts['state_from_locality']:>10,}")
    say("  by real_source: " + ", ".join(f"{k} {v:,} ({pct(v, total)})" for k, v in by_source.most_common()))
    if unmapped:
        say(f"  categories not directly in mapping: {sum(unmapped.values()):,} records, "
            f"{len(unmapped)} categories (top: {', '.join(f'{k} {v}' for k, v in unmapped.most_common(5))})")
    say("")
    for k, v in paths.items():
        say(f"written: {os.path.relpath(v, HERE)}")


# ---------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Collect all Overture places for one Australian state.")
    ap.add_argument("--state", required=True, choices=STATES)
    ap.add_argument("--dry-run", action="store_true", help="list tiles and estimates only; download nothing")
    ap.add_argument("--process-only", action="store_true", help="do not download; process finished tiles")
    ap.add_argument("--release", help="Overture release, e.g. 2026-12-16.0 (default: latest)")
    ap.add_argument("--max-tile-w", type=float, default=3.5)
    ap.add_argument("--max-tile-h", type=float, default=2.5)
    a = ap.parse_args()
    cmd_line = "python overture_collector.py " + " ".join(sys.argv[1:])
    st = a.state

    good, bad, pc_states, place_states = load_postcodes()
    if not good.get(st):
        stop(f"no usable postcode coordinates for {st}")
    bbox = state_bbox(good[st])
    tiles, nx, ny = make_tiles(bbox, a.max_tile_w, a.max_tile_h)
    say(f"State {st}: {len(good[st])} postcode points used; bbox W,S,E,N = {bbox} (margin {MARGIN_DEG} deg)")
    bad_st = [b for b in bad if b[0] == st]
    say(f"Bad postcode coordinates ignored: {len(bad)} in total, {len(bad_st)} for {st}")
    for s, lbl, why in bad_st:
        say(f"  - {lbl}: {why}")

    release = a.release or latest_release()
    say(f"Overture release: {release}" + ("" if a.release else " (latest)"))
    tdir = os.path.join(TILES_DIR, release, st)

    status = []
    for t in tiles:
        done = os.path.join(tdir, tile_name(t) + ".done.json")
        status.append(os.path.exists(done))
    todo = [t for t, s in zip(tiles, status) if not s]
    lo, hi = estimate_minutes(todo)
    need_gb = MIN_FREE_GB + sum((e - w) * (n - s) for w, s, e, n in todo) * GB_PER_SQ_DEG_UPPER
    have_gb = free_gb(HERE)
    say(f"Tiles: {len(tiles)} ({nx} x {ny}, each at most {a.max_tile_w} x {a.max_tile_h} deg); "
        f"finished {len(tiles) - len(todo)}, to download {len(todo)}")
    for t, s in zip(tiles, status):
        say(f"  {'done ' if s else 'todo '} {tile_name(t)}   {(t[2] - t[0]):.2f} x {(t[3] - t[1]):.2f} deg")
    say(f"Estimated download time: about {lo:.0f}-{hi:.0f} minutes (ESTIMATE only: ~{STARTUP_MIN:.0f} min startup per "
        f"call + data; real time depends on how many places a tile has and on the network)")
    say(f"Disk: {have_gb:.1f} GB free on this drive; needed (rough, incl. {MIN_FREE_GB:.0f} GB reserve) {need_gb:.1f} GB")

    if a.dry_run:
        say("")
        say("Dry run: nothing downloaded.")
        return
    if have_gb < need_gb:
        stop(f"not enough free disk space ({have_gb:.1f} GB free, {need_gb:.1f} GB needed)")
    if a.process_only and todo:
        stop(f"--process-only, but {len(todo)} tile(s) are not downloaded yet")

    os.makedirs(tdir, exist_ok=True)
    log_path = os.path.join(tdir, "download_log.txt")
    t_dl = time.time()
    for k, t in enumerate(todo, 1):
        if free_gb(HERE) < MIN_FREE_GB:
            stop(f"free disk space fell below {MIN_FREE_GB} GB")
        say("")
        say(f"[{k}/{len(todo)}] downloading {tile_name(t)}  ({datetime.now().strftime('%H:%M:%S')})")
        download_tile(t, release, tdir, log_path)
    t_dl = time.time() - t_dl if todo else 0.0

    tiles_done = []
    for t in tiles:
        with open(os.path.join(tdir, tile_name(t) + ".done.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        f = os.path.join(tdir, d["file"]) if d.get("file") else ""
        if f and not os.path.exists(f):
            stop(f"{f} is marked done but the file is missing")
        d["path"] = f
        tiles_done.append(d)
    say("")
    say("Processing (DuckDB, local files only) ...")
    process(st, release, tiles_done, bbox, tiles, cmd_line, bad, pc_states, place_states, t_dl)


if __name__ == "__main__":
    main()
