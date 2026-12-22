"""
import_google_file.py - import business_urls.xlsx (your Google Maps scraper output) as source='google' businesses.

    python engine/import_google_file.py            # DRY RUN (default): counts, 5 sample rows, size estimate,
                                                   #   report file. Writes NOTHING to Supabase.
    python engine/import_google_file.py --apply    # really write (upsert on google_place_key; only new / changed
                                                   #   rows are sent; running it again creates no duplicates)

- The original file is never opened for writing: a COPY is made in data/imports/ and only the copy is read
  (openpyxl; if that fails, a plain zip/XML reader).
- google_place_key = the 0x...:0x... id in the listing link. Repeated listings: first kept, others reported.
  No key readable: reported, imported with "nokey:" + hash of the link (that prefix IS the flag; it can never
  clash with a real Google key).
- google_category: the file has NO category column -> left empty; final_category_id left empty.
- Emails: only what is in the file; values that are not valid e-mail addresses (e.g. text glued on:
  '...org.aumental') are dropped and listed, never repaired or guessed.
- state / location_id: from the nearest location <= 50 km (same rule as Overture rows; the file has no address).
- field_sources (source = google) for phone, website and every e-mail.  enrich_status = 'google_only'
  (allowed after engine/sql/engine_google_1.sql).
- location_stats.google_rows = number of Google rows linked to each location (only changed counts are sent).
- Size check before writing: refused if the database would go above engine_settings.size_limit_mb (max 400).
Engine key only from engine/.env (never printed).
"""

import argparse
import hashlib
import os
import re
import shutil
import zipfile
from collections import Counter
from datetime import datetime
from xml.etree import ElementTree as ET

import common as C
import overture_area as OA
import overture_collector as OC

SRC = os.path.join(C.ROOT, "business_urls.xlsx")
IMPORTS = os.path.join(C.ROOT, "data", "imports")
KEY_RE = re.compile(r"(0x[0-9a-f]+:0x[0-9a-f]+)", re.I)
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.([A-Za-z]{2,})$")
GOOD_TLDS = {"com", "org", "net", "edu", "gov", "info", "biz", "io", "co", "health", "online", "life", "care",
             "clinic", "me", "app", "xyz", "site", "website", "email", "group", "services", "studio", "space",
             "today", "world", "help", "net", "consulting", "solutions", "center", "centre", "tech", "global"}
NEED = ["business_name", "phone", "website_home_url", "email", "other_emails", "listing_url", "business_lat",
        "business_lng", "state"]
COMPARE = ["name", "phone", "phone_e164", "email", "emails", "website_url", "domain", "state", "country",
           "latitude", "longitude", "maps_url", "location_id", "enrich_status"]


# ---------------------------------------------------------------------------------------------- reading
AU_BOX = (-44.0, -9.0, 112.0, 154.0)   # lat min, lat max, lng min, lng max (mainland + Tasmania)

def read_xlsx(path):
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        it = wb.worksheets[0].iter_rows(values_only=True)
        hdr = [str(h).strip() if h is not None else "" for h in next(it)]
        rows = [list(r) for r in it]
        wb.close()
        return hdr, rows, "openpyxl"
    except Exception as e:  # noqa: BLE001
        C.say(f"openpyxl could not read the file ({type(e).__name__}: {e}); using the zip/XML reader")
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    table = []
    for row in sheet.find("m:sheetData", ns).findall("m:row", ns):
        vals = {}
        for c in row.findall("m:c", ns):
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            t = c.get("t")
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
            else:
                val = v.text if v is not None else None
            vals[idx - 1] = val
        table.append([vals.get(i) for i in range(max(vals) + 1)] if vals else [])
    hdr = [str(h).strip() if h is not None else "" for h in table[0]]
    return hdr, table[1:], "zip/XML reader"


# ---------------------------------------------------------------------------------------------- cleaning
def phone_e164(raw):
    """AU phone text -> E.164 for STORAGE (toll-free numbers kept; the merge never matches them by phone)."""
    s = str(raw or "").strip()
    d = re.sub(r"\D", "", s)
    if not d:
        return ""
    if s.startswith("+"):
        num = d
    elif d.startswith("61") and len(d) == 11:
        num = d
    elif d.startswith("0") and len(d) == 10:
        num = "61" + d[1:]
    elif len(d) == 10 and d[:4] in ("1300", "1800") or len(d) == 6 and d.startswith("13"):
        num = "61" + d
    else:
        return ""
    return "+" + num if re.fullmatch(r"[0-9]{6,15}", num) else ""


def valid_email(e):
    e = (e or "").strip().strip(".,;").lower()
    m = EMAIL_RE.match(e)
    if not m:
        return ""
    tld = m.group(1).lower()
    return e if (len(tld) == 2 or tld in GOOD_TLDS) else ""


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Import business_urls.xlsx as Google businesses")
    ap.add_argument("--apply", action="store_true", help="really write (default: dry run)")
    a = ap.parse_args()
    C.utf8_console()
    C.say(f"MODE: {'APPLY (writes to Supabase)' if a.apply else 'DRY RUN (writes nothing to Supabase)'}")

    os.makedirs(IMPORTS, exist_ok=True)
    copy = C.free_name(os.path.join(IMPORTS, f"business_urls_copy_{datetime.now():%Y%m%d}.xlsx"))
    shutil.copy2(SRC, copy)
    hdr, raw, how = read_xlsx(copy)
    C.say(f"read the COPY {os.path.relpath(copy, C.ROOT)} with {how}: {len(raw):,} rows")
    miss = [c for c in NEED if c not in hdr]
    if miss:
        C.stop(f"columns {miss} not found. Columns in the file: {hdr}")
    ix = {c: hdr.index(c) for c in hdr}
    has_category = any(c in ix for c in ("category", "google_category"))

    db = C.connect()
    st = OA.settings(db)
    locs = OA.get_all(db, "/locations", {"select": "id,state,city,postcode,latitude,longitude", "country": "eq.AU",
                                         "order": "id"}, "read AU locations")
    finder = OA.Locator(locs)

    rows, repeats, nokey, dropped_emails, seen, outside = [], [], [], [], {}, []
    for n, r in enumerate(raw, start=2):
        g = lambda c: r[ix[c]] if ix[c] < len(r) else None  # noqa: E731
        url = str(g("listing_url") or "").strip()
        m = KEY_RE.search(url)
        if m:
            key = m.group(1).lower()
        else:
            key = "nokey:" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:20]
            nokey.append((n, str(g("business_name") or ""), url[:120]))
        if key in seen:
            repeats.append((n, str(g("business_name") or ""), key, seen[key]))
            continue
        seen[key] = n
        lat, lng = fnum(g("business_lat")), fnum(g("business_lng"))
        if lat is None or lng is None or not (AU_BOX[0] <= lat <= AU_BOX[1] and AU_BOX[2] <= lng <= AU_BOX[3]):
            outside.append((n, str(g("business_name") or ""), lat, lng, str(g("search_place") or "")))
            continue                           # not in Australia (or no point): skipped, never stored as AU
        loc = finder.find(lat, lng, None) if lat is not None else None
        site = str(g("website_home_url") or "").strip()
        dom = OC.norm_domain(site) if site else ""
        mails = []
        for e in [g("email")] + re.split(r"[;,|\s]+", str(g("other_emails") or "")):
            if not e or not str(e).strip():
                continue
            v = valid_email(str(e))
            if v:
                if v not in mails:
                    mails.append(v)
            else:
                dropped_emails.append((n, str(e).strip()[:80]))
        phone = str(g("phone") or "").strip()
        rows.append({
            "_line": n, "source": "google", "google_place_key": key, "name": str(g("business_name") or "").strip(),
            "google_category": "", "phone": phone, "phone_e164": phone_e164(phone),
            "email": mails[0] if mails else "", "emails": mails,
            "website_url": site, "domain": "" if (not dom or OC.is_excluded(dom)) else dom,
            "address": "", "state": loc["state"] if loc else "", "country": "AU",
            "latitude": lat, "longitude": lng, "maps_url": url,
            "location_id": loc["id"] if loc else None, "enrich_status": "google_only",
        })

    # existing Google rows -> new / changed / unchanged
    have = {b["google_place_key"]: b for b in OA.get_all(db, "/businesses", {
        "select": "id,source,google_place_key," + ",".join(COMPARE), "google_place_key": "not.is.null",
        "order": "id"}, "read existing Google rows")}
    send, new, changed, unchanged, protected = [], 0, 0, 0, 0
    for r in rows:
        b = {k: v for k, v in r.items() if not k.startswith("_")}
        old = have.get(r["google_place_key"])
        if old is None:
            new += 1
            send.append(r)
        elif old["source"] != "google":
            protected += 1                     # already merged ('both'): never overwritten by this import
        elif tuple(_c(old.get(k)) for k in COMPARE) != tuple(_c(b.get(k)) for k in COMPARE):
            changed += 1
            send.append(r)
        else:
            unchanged += 1

    linked = sum(1 for r in rows if r["location_id"])
    by_state = Counter(r["state"] or "(no location)" for r in rows)
    fs_count = sum((1 if r["phone"] else 0) + (1 if r["website_url"] else 0) + len(r["emails"]) for r in send)

    # report
    lines = []
    def w(s=""):
        lines.append(s)
        C.say(s)
    w("=" * 90)
    w(f"Google rows in file {len(raw):,}; repeated listings dropped {len(repeats)}; no readable key {len(nokey)}; "
      f"unique Google businesses {len(rows):,}")
    w(f"skipped, point outside Australia or missing: {len(outside)} "
      f"(searched places: {dict(Counter(o[4] for o in outside).most_common(5))})")
    for o in outside[:8]:
        w(f"    line {o[0]} '{o[1][:40]}' {o[2]},{o[3]} (search_place {o[4]})")
    w(f"category: the file has {'a' if has_category else 'NO'} category column -> google_category / final_category_id "
      f"left empty (no unmapped category list possible)")
    w(f"linked to a location (<= 50 km): {linked:,}; not linked: {len(rows) - linked}; state from location: "
      f"{dict(by_state.most_common(6))}")
    w(f"with phone {sum(1 for r in rows if r['phone']):,} (E.164 {sum(1 for r in rows if r['phone_e164']):,}), "
      f"website {sum(1 for r in rows if r['website_url']):,} (own domain {sum(1 for r in rows if r['domain']):,}), "
      f"email {sum(1 for r in rows if r['email']):,}")
    w(f"e-mails dropped (not a valid address; not repaired): {len(dropped_emails)}")
    for d in dropped_emails[:15]:
        w(f"    line {d[0]}: {d[1]}")
    w(f"repeated listings (first kept):")
    for rp in repeats:
        w(f"    line {rp[0]} '{rp[1][:40]}' = line {rp[3]} ({rp[2]})")
    if nokey:
        w("rows without a readable key (imported with a nokey: key):")
        for k in nokey:
            w(f"    line {k[0]} '{k[1][:40]}' {k[2]}")
    w("")
    w(f"compared with the database: new {new:,}, changed {changed:,}, unchanged {unchanged:,}, already merged "
      f"(never overwritten) {protected:,}")
    w(f"would send: businesses {len(send):,}, field_sources {fs_count:,}")
    size0 = C.db_size_mb(db)
    est = (len(send) + fs_count / 3) * float(st["est_mb_per_1000_rows"]) / 1000.0
    w(f"database size now {size0} MB; estimate after {size0 + est:.1f} MB (limit {st['size_limit_mb']:.0f} MB)")
    w("")
    w("5 SAMPLE ROWS (exactly what would be sent):")
    for r in (send or rows)[:5]:
        w("   " + str({k: v for k, v in r.items() if not k.startswith("_")}))
    os.makedirs(C.REPORTS, exist_ok=True)
    rep = C.free_name(os.path.join(C.REPORTS, "google_import_dryrun.txt" if not a.apply else "google_import_apply.txt"))
    with open(rep, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    w(f"report: {os.path.relpath(rep, C.ROOT)}")

    if not a.apply:
        C.say("DRY RUN finished: nothing was written to Supabase.")
        return
    if size0 + est > st["size_limit_mb"]:
        C.stop(f"REFUSED: about {size0 + est:.1f} MB would be above the {st['size_limit_mb']:.0f} MB limit")

    # ------------------------------------------------------------------------------------------ APPLY
    body = [{k: v for k, v in r.items() if not k.startswith("_")} for r in send]
    for i in range(0, len(body), OA.BATCH):
        db.upsert("businesses", body[i:i + OA.BATCH], "google_place_key", f"google businesses batch {i // OA.BATCH + 1}")
        C.say(f"   businesses: {min(i + OA.BATCH, len(body)):,}/{len(body):,}")
    ids = {}
    keys = [r["google_place_key"] for r in send]
    for i in range(0, len(keys), 100):
        part = keys[i:i + 100]
        for b in db.call("GET", "/businesses", "read Google ids", params={
                "select": "id,google_place_key", "google_place_key": "in.(" + ",".join(f'"{k}"' for k in part) + ")"}).json():
            ids[b["google_place_key"]] = b["id"]
    missing = [k for k in keys if k not in ids]
    if missing:
        C.stop(f"{len(missing)} Google rows not found after loading, e.g. {missing[:3]}")
    fs = []
    for r in send:
        bid = ids[r["google_place_key"]]
        vals = [("phone", r["phone"]), ("website", r["website_url"])] + [("email", e) for e in r["emails"]]
        for field, value in vals:
            if value:
                fs.append({"business_id": bid, "field": field, "value": value, "source": "google",
                           "source_id": r["google_place_key"], "source_record_id": None, "is_current": True,
                           "note": "business_urls.xlsx"})
    for i in range(0, len(fs), OA.BATCH):
        db.rpc("loader_upsert_field_sources", f"field_sources batch {i // OA.BATCH + 1}", {"rows": fs[i:i + OA.BATCH]})
    C.say(f"   field_sources: {len(fs):,}")

    # location_stats.google_rows (all Google rows of the file, linked by location; only changed counts sent)
    cnt = Counter(r["location_id"] for r in rows if r["location_id"])
    cur = {s["location_id"]: s["google_rows"] for s in OA.get_all(db, "/location_stats", {
        "select": "location_id,google_rows", "google_rows": "gt.0", "order": "location_id"}, "read google counts")}
    upd = [{"location_id": lid, "google_rows": n} for lid, n in cnt.items() if cur.get(lid) != n]
    OA.upsert_batches(db, "location_stats", upd, "location_id", "location_stats google_rows")
    C.say(f"   location_stats google_rows: {len(upd)} location(s) updated")

    size1 = C.db_size_mb(db)
    total = db.count("businesses", {"source": "eq.google"})
    C.say("")
    C.say("VERIFY")
    C.say(f"   businesses source=google in the database: {total:,}   (unique Google businesses in the file: {len(rows):,})"
          f"   {'OK' if total == len(rows) - protected else 'DIFFERENT'}")
    C.say(f"   database size: before {size0} MB -> after {size1} MB (limit {st['size_limit_mb']:.0f} MB)")


def _c(v):
    if isinstance(v, float):
        return round(v, 6)
    if isinstance(v, list):
        return tuple(v)
    return v


if __name__ == "__main__":
    main()
