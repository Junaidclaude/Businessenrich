"""
analyze_places.py - READ-ONLY quality analysis of Overture "places" data for Canberra.

Usage:
    python analyze_places.py --check   -> only the Excel safety checks, printed to screen, no file written
    python analyze_places.py           -> safety checks + full analysis, saved to analysis_output.txt

Inputs (never modified):
    places_canberra.parquet   Overture places (read with duckdb)
    business_urls.xlsx        Your Google data (read by unzipping + parsing XML, never saved)
Output:
    analysis_output.txt               (report)
    new_overture_mental_health.csv    (Overture mental-health records not in the Google data)
"""

import csv
import os
import random
import re
import statistics
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter

try:
    import duckdb          # only the Overture analysis needs it; the helpers below work without it
except ImportError:       # (the server runs pilot_enrich / people_find without duckdb)
    duckdb = None

# Project folder = the folder above scripts/. Paths below are relative to it, so the script works
# from wherever it is started (folder layout: docs/MOVES.md).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARQUET = os.path.join(ROOT, "data", "overture", "places_canberra.parquet").replace("\\", "/")
XLSX = os.path.join(ROOT, "business_urls_full.xlsx")  # override with:  --xlsx other_file.xlsx
OUTPUT = os.path.join(ROOT, "data", "reports", "analysis_output.txt")

BBOX = {"west": 149.05, "south": -35.35, "east": 149.20, "north": -35.20}
NEEDED_XLSX_COLUMNS = ["business_name", "website_home_url", "business_lat", "business_lng"]
OPTIONAL_XLSX_COLUMNS = ["phone", "email", "other_emails", "state", "category", "website_url",
                         "listing_url", "keyword", "found_from", "search_postcode", "search_place",
                         "search_lat", "search_lng", "distance_km"]
CSV_OUT = os.path.join(ROOT, "data", "reports", "new_overture_mental_health.csv")

# ---------------------------------------------------------------- approved lists
NON_BUSINESS_CATEGORIES = {
    # nature / outdoor
    "park", "mountain", "lake", "river", "beach", "forest", "nature_reserve", "national_park",
    "botanical_garden", "dog_park", "playground", "skate_park", "hiking_trail",
    "mountain_bike_trail", "rock_climbing_spot", "geographic_entities",
    # monuments / public spaces
    "historic_site", "historic_mission", "monument", "memorial_site", "sculpture_statue",
    "sculpture_park", "street_art", "public_plaza", "public_fountain", "bridge", "pier",
    # transport / infrastructure
    "parking", "bus_station", "train_station", "light_rail_and_subway_station", "taxi_stand",
    "airport", "airport_terminal", "ev_charging_station", "atm", "package_locker",
    # government / civic
    "government_office", "government_department", "community_and_government", "embassy",
    "post_office", "police_station", "fire_station", "courthouse", "jail_or_prison",
    "military_site", "military_base", "department_of_motor_vehicles",
    "immigration_and_naturalization_office", "public_safety_service", "ambulance_or_ems_service",
    # religious (plus every *_place_of_worship, handled in code)
    "place_of_worship",
    # public education
    "school", "public_school", "elementary_school", "middle_school", "high_school",
    "college_university", "campus_building", "university_housing", "student_union", "library",
    # residential
    "condominium", "apartment", "low_income_housing", "homeowner_association",
    # sports grounds
    "tennis_court", "soccer_field", "cricket_ground", "hockey_field", "rugby_pitch",
    "volleyball_court", "squash_court", "stadium", "stadium_arena", "track_stadium",
    "football_stadium", "soccer_stadium", "rugby_stadium", "baseball_stadium",
}

MENTAL_HEALTH_CATEGORIES = [
    "counseling", "psychology", "behavioral_or_mental_health_clinic", "psychiatry",
    "psychotherapy", "marriage_or_relationship_counseling", "hypnotherapy", "sex_therapy",
    "abuse_and_addiction_treatment_center", "alcohol_and_drug_treatment_center",
]
SEPARATE_CATEGORIES = ["life_coach", "meditation_center"]

# Social / directory / link-shortener domains that are NOT a business's own website.
# A domain is excluded if it equals one of these or ends with "." + one of these.
EXCLUDED_WEBSITE_DOMAINS = [
    "facebook.com", "fb.com", "fb.me", "m.me", "instagram.com", "wikipedia.org", "wikimedia.org",
    "linkedin.com", "twitter.com", "x.com", "youtube.com", "youtu.be", "tiktok.com",
    "pinterest.com", "pinterest.com.au", "snapchat.com", "threads.net", "whatsapp.com", "wa.me",
    "t.me", "google.com", "google.com.au", "goo.gl", "g.page", "business.site", "linktr.ee",
    "bit.ly", "yelp.com", "yelp.com.au", "tripadvisor.com", "tripadvisor.com.au",
    "foursquare.com", "yellowpages.com.au", "truelocal.com.au", "localsearch.com.au",
    "hotfrog.com.au", "startlocal.com.au", "healthengine.com.au", "hotdoc.com.au",
    "booking.com", "airbnb.com", "airbnb.com.au", "ubereats.com", "menulog.com.au",
    "doordash.com", "apple.com",
    "yalwa.com.au", "au.localize123.com",  # directory sites (approved 2026-12-18)
]

GENERIC_EMAIL_PREFIXES = ["info", "contact", "admin", "hello", "office", "enquiries", "reception"]

# ---------------------------------------------------------------- output helper
_lines = []


def out(text=""):
    _lines.append(str(text))
    print(text)


def pct(part, whole):
    return f"{(100.0 * part / whole):.1f}%" if whole else "n/a"


def header(title):
    out("")
    out("=" * 78)
    out(title)
    out("=" * 78)


# ---------------------------------------------------------------- domain helpers
def normalize_domain(url):
    """lowercase, no http/https, no www, no path. Returns '' if nothing usable."""
    if url is None:
        return ""
    d = str(url).strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = re.sub(r"^www\.", "", d)
    d = re.split(r"[/?#]", d, maxsplit=1)[0]  # drop path (and any ?query / #fragment)
    d = d.split(":", 1)[0]                     # drop a :port if present
    return d.strip(".")


def is_excluded_domain(domain):
    return any(domain == x or domain.endswith("." + x) for x in EXCLUDED_WEBSITE_DOMAINS)


def real_domains(websites):
    """Own-website domains of a record (social/directory domains removed)."""
    result = []
    for w in websites or []:
        d = normalize_domain(w)
        if d and not is_excluded_domain(d) and d not in result:
            result.append(d)
    return result


# ---------------------------------------------------------------- XLSX reader (read-only)
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def col_index(cell_ref):
    letters = "".join(ch for ch in cell_ref if ch.isalpha())
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def read_xlsx(path):
    """Returns (sheet_names, used_sheet, rows, cell_type_counts). Opens the file read-only."""
    try:
        zf = zipfile.ZipFile(path, "r")
    except PermissionError as e:
        out(f"STOP: cannot open {path} - it looks locked (is it open in Excel?). Error: {e}")
        sys.exit(3)

    with zf:
        # shared strings
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(NS + "si"):
                parts = [t.text or "" for t in si.findall(NS + "t")]
                parts += [t.text or "" for r in si.findall(NS + "r") for t in r.findall(NS + "t")]
                shared.append("".join(parts))

        # first sheet in workbook order
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets = wb.find(NS + "sheets").findall(NS + "sheet")
        sheet_names = [s.get("name") for s in sheets]
        first_rid = sheets[0].get(REL_NS + "id")
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        target = None
        for rel in rels.findall(PKG_REL_NS + "Relationship"):
            if rel.get("Id") == first_rid:
                target = rel.get("Target")
        if target.startswith("/"):
            sheet_path = target.lstrip("/")
        else:
            sheet_path = "xl/" + target

        rows = []
        type_counts = Counter()
        with zf.open(sheet_path) as fh:
            for _event, el in ET.iterparse(fh, events=("end",)):
                if el.tag != NS + "row":
                    continue
                cells = {}
                next_col = 0
                for c in el.findall(NS + "c"):
                    ref = c.get("r")
                    idx = col_index(ref) if ref else next_col
                    next_col = idx + 1
                    t = c.get("t", "n")
                    v = c.find(NS + "v")
                    if t == "s":
                        val = shared[int(v.text)] if v is not None and v.text else ""
                    elif t == "inlineStr":
                        isel = c.find(NS + "is")
                        val = "".join(x.text or "" for x in isel.iter(NS + "t")) if isel is not None else ""
                    elif t in ("str", "e"):
                        val = v.text if v is not None and v.text else ""
                    elif t == "b":
                        val = "TRUE" if v is not None and v.text == "1" else "FALSE"
                    else:  # "n" (number) or "d" (date as text)
                        val = v.text if v is not None and v.text else ""
                    if v is not None or t == "inlineStr":
                        type_counts[t] += 1
                    cells[idx] = val
                if cells:
                    width = max(cells) + 1
                    rows.append([cells.get(i, "") for i in range(width)])
                el.clear()
    return sheet_names, sheet_names[0], rows, type_counts


def to_float(x):
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return None


def listing_key(url):
    """Google place id from a maps listing URL (the '0x...:0x...' part), or '' if not found."""
    m = re.search(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", str(url or ""))
    return m.group(1) if m else ""


def phone_key(phone):
    """digits only, last 9 digits ('' if fewer than 9 digits)."""
    digits = re.sub(r"\D", "", str(phone or ""))
    return digits[-9:] if len(digits) >= 9 else ""


def in_bbox(lat, lng):
    return BBOX["south"] <= lat <= BBOX["north"] and BBOX["west"] <= lng <= BBOX["east"]


def excel_checks():
    """Safety checks 1-4. Returns list of dicts for in-bbox rows, or exits on problems."""
    header(f"EXCEL SAFETY CHECKS ({XLSX}, read-only)")
    sheet_names, used, rows, type_counts = read_xlsx(XLSX)
    out(f"Sheets in file: {sheet_names}   -> using first sheet: '{used}'")

    out("")
    out("Check 1 - cell types found (s=shared string, inlineStr=inline string, "
        "str=formula string, n=number, b=boolean, e=error):")
    for t, n in sorted(type_counts.items()):
        out(f"   {t}: {n}")

    # header = first row with any non-empty value
    while rows and not any(str(v).strip() for v in rows[0]):
        rows.pop(0)
    head = [str(h).strip() for h in rows[0]]
    data = [r for r in rows[1:] if any(str(v).strip() for v in r)]

    out("")
    out("Check 2 - header row:")
    out(f"   {head}")
    for i, r in enumerate(data[:3], 1):
        out(f"   data row {i}: {r}")
    out(f"   total data rows (non-empty): {len(data)}")

    out("")
    out("Check 3 - needed columns:")
    missing = [c for c in NEEDED_XLSX_COLUMNS if c not in head]
    for c in NEEDED_XLSX_COLUMNS:
        out(f"   {c}: {'FOUND' if c in head else 'MISSING'}")
    out("   optional columns:")
    for c in OPTIONAL_XLSX_COLUMNS:
        out(f"   {c}: {'FOUND' if c in head else 'not present'}")
    if missing:
        out(f"STOP: missing column(s) {missing}. Real header names are: {head}")
        sys.exit(2)

    ix = {c: head.index(c) for c in NEEDED_XLSX_COLUMNS + OPTIONAL_XLSX_COLUMNS if c in head}

    def get(row, col):
        i = ix.get(col)
        return row[i] if i is not None and i < len(row) else ""

    out("")
    out("   count by 'state' column (all rows):")
    for s, c in Counter(str(get(r, "state")).strip() or "(empty)" for r in data).most_common():
        out(f"     {s:<12} {c}")

    with_coords, inside, bad_coords = [], [], 0
    for r in data:
        lat_raw, lng_raw = get(r, "business_lat"), get(r, "business_lng")
        if not str(lat_raw).strip() or not str(lng_raw).strip():
            continue
        lat, lng = to_float(lat_raw), to_float(lng_raw)
        if lat is None or lng is None:
            bad_coords += 1
            continue
        rec = {"name": get(r, "business_name"), "website": get(r, "website_home_url"),
               "phone": get(r, "phone"), "email": get(r, "email"),
               "category": get(r, "category"), "lat": lat, "lng": lng,
               "listing_key": listing_key(get(r, "listing_url"))}
        rec["cols"] = {c: str(get(r, c)).strip() for c in OPTIONAL_XLSX_COLUMNS}
        with_coords.append(rec)
        if in_bbox(lat, lng):
            inside.append(rec)

    out("")
    out("Check 4 - coordinates:")
    out(f"   rows with non-empty business_lat AND business_lng: {len(with_coords)}")
    out(f"   of those, not a valid number: {bad_coords}")
    out(f"   inside bbox W={BBOX['west']} S={BBOX['south']} E={BBOX['east']} N={BBOX['north']}: {len(inside)}")
    if with_coords:
        lats = [x["lat"] for x in with_coords]
        lngs = [x["lng"] for x in with_coords]
        out(f"   lat range in file: {min(lats):.4f} .. {max(lats):.4f}")
        out(f"   lng range in file: {min(lngs):.4f} .. {max(lngs):.4f}")
        outside_au = [x for x in with_coords if not (-44 <= x["lat"] <= -10 and 112 <= x["lng"] <= 154)]
        out(f"   rows OUTSIDE Australia (rough box lat -44..-10, lng 112..154): {len(outside_au)}")
        for x in outside_au[:5]:
            out(f"     e.g. {x['name']} ({x['lat']:.4f}, {x['lng']:.4f})")

    uniq = {}
    for x in inside:
        key = x["listing_key"] or (x["name"].strip().lower(), round(x["lat"], 4), round(x["lng"], 4))
        uniq.setdefault(key, x)
    out(f"   UNIQUE businesses inside bbox (same Google place found from several postcodes "
        f"counted once): {len(uniq)}")
    return list(uniq.values()), with_coords


# ---------------------------------------------------------------- Overture loading
def load_overture():
    con = duckdb.connect()
    con.execute(f"CREATE VIEW p AS SELECT * FROM read_parquet('{PARQUET}')")
    schema = {row[0]: row[1] for row in con.execute("DESCRIBE p").fetchall()}

    header("SCHEMA CHECK (places_canberra.parquet)")
    need = ["id", "names", "taxonomy", "websites", "emails", "phones", "confidence",
            "operating_status", "sources"]
    for c in need:
        out(f"   {c}: {'FOUND  ' + schema[c][:70] if c in schema else 'MISSING'}")
    if any(c not in schema for c in need):
        out("STOP: a needed column is missing from the parquet file.")
        sys.exit(2)

    rows = con.execute("""
        SELECT id, names."primary", taxonomy."primary", taxonomy.alternates,
               websites, emails, phones, confidence, operating_status, sources, addresses
        FROM p
    """).fetchall()
    recs = []
    for (pid, name, cat, alts, webs, emails, phones, conf, status, sources, addrs) in rows:
        a = (addrs or [{}])[0] or {}
        address = ", ".join(x for x in (a.get("freeform"), a.get("locality"), a.get("postcode")) if x)
        main_src = next((s for s in (sources or []) if s.get("property") == ""), None)
        recs.append({
            "id": pid, "name": (name or "").strip(), "cat": cat, "alts": alts or [],
            "websites": webs or [], "emails": emails or [], "phones": phones or [],
            "conf": conf, "status": status,
            "dataset": main_src["dataset"] if main_src else "(none)",
            "license": main_src.get("license") if main_src else "(none)",
            "address": address,
            "update_time": main_src.get("update_time") if main_src else None,
        })
    return recs


def is_business_like(r):
    if not r["name"] or r["cat"] is None:
        return False
    if r["cat"] in NON_BUSINESS_CATEGORIES or r["cat"].endswith("_place_of_worship"):
        return False
    return True


def contact_line(label, group):
    n = len(group)
    w_any = sum(1 for r in group if r["websites"])
    w_real = sum(1 for r in group if real_domains(r["websites"]))
    ph = sum(1 for r in group if r["phones"])
    em = sum(1 for r in group if r["emails"])
    return (f"{label:<34} records={n:<5} website(any)={w_any} ({pct(w_any, n)})  "
            f"website(own)={w_real} ({pct(w_real, n)})  phone={ph} ({pct(ph, n)})  "
            f"email={em} ({pct(em, n)})")


# ---------------------------------------------------------------- main analysis
def main():
    global XLSX
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    check_only = "--check" in sys.argv
    if "--xlsx" in sys.argv:
        XLSX = sys.argv[sys.argv.index("--xlsx") + 1]
        if not os.path.exists(XLSX):  # not found from the current folder -> look from the project folder
            XLSX = os.path.join(ROOT, XLSX)

    google_in_bbox, google_all = excel_checks()
    if check_only:
        print("\n(--check mode: nothing written. Run without --check for the full analysis.)")
        return

    recs = load_overture()
    total = len(recs)
    out(f"   total Overture records: {total}")

    # 1 ---------------------------------------------------------------
    header("1. TOP 40 PRIMARY CATEGORIES")
    cats = Counter(r["cat"] for r in recs if r["cat"] is not None)
    out(f"   (records with NO category: {sum(1 for r in recs if r['cat'] is None)} - reported in section 2b)")
    for i, (c, n) in enumerate(cats.most_common(40), 1):
        flag = "  <- non-business (excluded)" if (c in NON_BUSINESS_CATEGORIES or c.endswith("_place_of_worship")) else ""
        out(f"   {i:>2}. {c:<40} {n:>5}{flag}")

    # 2 ---------------------------------------------------------------
    header("2. BUSINESS-LIKE RECORDS")
    biz = [r for r in recs if is_business_like(r)]
    no_name = sum(1 for r in recs if not r["name"])
    excluded_cat = sum(1 for r in recs if r["cat"] is not None and
                       (r["cat"] in NON_BUSINESS_CATEGORIES or r["cat"].endswith("_place_of_worship")))
    out("   Rule: has a name AND has a category AND category not in the approved exclusion list")
    out(f"   ({len(NON_BUSINESS_CATEGORIES)} listed categories + every '*_place_of_worship').")
    out(f"   records without a name:            {no_name}")
    out(f"   records in excluded categories:    {excluded_cat}")
    out(f"   records with no category:          {sum(1 for r in recs if r['cat'] is None)}")
    out(f"   BUSINESS-LIKE records:             {len(biz)} of {total} ({pct(len(biz), total)})")

    header("2b. RECORDS WITH NO CATEGORY (not in business-like numbers)")
    nocat = [r for r in recs if r["cat"] is None]
    n = len(nocat)
    out(f"   total: {n}")
    out(f"   with a name:          {sum(1 for r in nocat if r['name'])} ({pct(sum(1 for r in nocat if r['name']), n)})")
    out(f"   with website (any):   {sum(1 for r in nocat if r['websites'])} ({pct(sum(1 for r in nocat if r['websites']), n)})")
    out(f"   with website (own):   {sum(1 for r in nocat if real_domains(r['websites']))} ({pct(sum(1 for r in nocat if real_domains(r['websites'])), n)})")
    out(f"   with phone:           {sum(1 for r in nocat if r['phones'])} ({pct(sum(1 for r in nocat if r['phones']), n)})")
    out(f"   with email:           {sum(1 for r in nocat if r['emails'])} ({pct(sum(1 for r in nocat if r['emails']), n)})")
    out("   10 examples (random, seed 42):")
    rnd = random.Random(42)
    for r in rnd.sample(nocat, min(10, n)):
        out(f"   - {r['name'] or '(no name)'} | web={r['websites'][:1]} | phone={r['phones'][:1]} | "
            f"email={r['emails'][:1]} | source={r['dataset']}")

    # 3 ---------------------------------------------------------------
    header("3. WEBSITE QUALITY (business-like records)")
    out("   Excluded (social / directory / shortener) domains - a domain is excluded if it equals")
    out("   one of these or is a subdomain of one (e.g. en.wikipedia.org, m.facebook.com):")
    for i in range(0, len(EXCLUDED_WEBSITE_DOMAINS), 6):
        out("     " + ", ".join(EXCLUDED_WEBSITE_DOMAINS[i:i + 6]))
    nb = len(biz)
    w_any = sum(1 for r in biz if r["websites"])
    w_own = sum(1 for r in biz if real_domains(r["websites"]))
    w_only_social = w_any - w_own
    out(f"   business-like records:                       {nb}")
    out(f"   with ANY website value:                      {w_any} ({pct(w_any, nb)})")
    out(f"   with an OWN website (after exclusions):      {w_own} ({pct(w_own, nb)})")
    out(f"   website present but ONLY social/directory:   {w_only_social} ({pct(w_only_social, nb)})")
    dom_counter = Counter()
    for r in biz:
        for w in r["websites"]:
            d = normalize_domain(w)
            if d and is_excluded_domain(d):
                dom_counter[d] += 1
    out("   most common excluded domains:")
    for d, c in dom_counter.most_common(10):
        out(f"     {d:<35} {c}")
    own_counter = Counter(d for r in biz for d in real_domains(r["websites"]))
    out("   most common OWN domains (chains/franchises show up here):")
    for d, c in own_counter.most_common(10):
        out(f"     {d:<35} {c}")

    # 4 ---------------------------------------------------------------
    header("4. EMAIL QUALITY (business-like records with an email)")
    with_email = [r for r in biz if r["emails"]]
    out(f"   business-like records with an email: {len(with_email)} ({pct(len(with_email), nb)})")

    all_emails = [(e.strip().lower(), r) for r in with_email for e in r["emails"] if e and e.strip()]
    generic = [e for e, _ in all_emails if e.split("@")[0] in GENERIC_EMAIL_PREFIXES]
    out("")
    out(f"   4a) generic role prefixes checked: {', '.join(p + '@' for p in GENERIC_EMAIL_PREFIXES)}")
    out(f"       total email addresses: {len(all_emails)}")
    out(f"       generic role emails:   {len(generic)} ({pct(len(generic), len(all_emails))})")
    out(f"       other emails:          {len(all_emails) - len(generic)} ({pct(len(all_emails) - len(generic), len(all_emails))})")
    prefix_counts = Counter(e.split("@")[0] for e, _ in all_emails)
    out("       most common prefixes (to spot other generic ones): " +
        ", ".join(f"{p}@={c}" for p, c in prefix_counts.most_common(15)))
    rec_all_generic = sum(1 for r in with_email
                          if all(e.strip().lower().split("@")[0] in GENERIC_EMAIL_PREFIXES for e in r["emails"]))
    out(f"       records where EVERY email is generic: {rec_all_generic} of {len(with_email)}")

    matches = 0
    has_both = 0
    for r in with_email:
        site_doms = {normalize_domain(w) for w in r["websites"]} - {""}
        if not site_doms:
            continue
        has_both += 1
        email_doms = {e.strip().lower().split("@")[-1] for e in r["emails"]}
        if email_doms & site_doms:
            matches += 1
    out("")
    out("   4b) email domain == website domain (exact, after removing www):")
    out(f"       records with email AND a website: {has_both}")
    out(f"       email domain matches website:     {matches} ({pct(matches, has_both)})")
    out(f"       no match (gmail/bigpond/other):   {has_both - matches} ({pct(has_both - matches, has_both)})")
    free = Counter(e.split("@")[-1] for e, _ in all_emails)
    out("       most common email domains: " + ", ".join(f"{d}={c}" for d, c in free.most_common(10)))

    out("")
    out("   4c) 20 random examples (seed 42): name | email | website")
    for r in random.Random(42).sample(with_email, min(20, len(with_email))):
        out(f"       - {r['name']} | {', '.join(r['emails'][:2])} | {', '.join(r['websites'][:2]) or '-'}")

    out("")
    out("   4d) by main source dataset (the source entry with an empty 'property'; the")
    out("       'Overture' entry on every record is only their confidence calculation):")
    out(f"       {'dataset':<15} {'biz records':>11} {'with email':>11} {'% email':>8}")
    ds_total = Counter(r["dataset"] for r in biz)
    ds_email = Counter(r["dataset"] for r in with_email)
    for ds, c in ds_total.most_common():
        out(f"       {ds:<15} {c:>11} {ds_email[ds]:>11} {pct(ds_email[ds], c):>8}")

    # 5 ---------------------------------------------------------------
    header("5. FRESHNESS / CONFIDENCE (all records)")
    confs = [r["conf"] for r in recs if r["conf"] is not None]
    out(f"   confidence: min={min(confs):.2f}  median={statistics.median(confs):.2f}  "
        f"mean={statistics.mean(confs):.2f}  max={max(confs):.2f}")
    bins = [(0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)]
    for lo, hi in bins:
        c = sum(1 for x in confs if lo <= x < hi)
        out(f"     {lo:.1f} - {min(hi, 1.0):.1f}: {c:>6} ({pct(c, len(confs))})")
    bconfs = [r["conf"] for r in biz if r["conf"] is not None]
    out(f"   business-like only: median confidence={statistics.median(bconfs):.2f}")
    out("   operating_status: " + ", ".join(f"{k or 'empty'}={v}" for k, v in
                                           Counter(r["status"] for r in recs).most_common()))
    years = Counter((r["update_time"] or "")[:4] or "unknown" for r in recs)
    out("   main-source update_time by year: " + ", ".join(f"{y}={c}" for y, c in sorted(years.items())))
    out("   (meta/Facebook records often show a recent date because Meta re-exports them; it does not")
    out("    prove someone checked the business recently.)")

    # 6 ---------------------------------------------------------------
    header("6. MENTAL-HEALTH-LIKE RECORDS")
    out("   categories: " + ", ".join(MENTAL_HEALTH_CATEGORIES))
    mh_set = set(MENTAL_HEALTH_CATEGORIES)
    mh_a = [r for r in recs if r["cat"] in mh_set]
    mh_b = [r for r in recs if r["cat"] in mh_set or (mh_set & set(r["alts"]))]
    out("   (a) = main category only;  (b) = main category OR alternates contain one of them")
    out("   " + contact_line("(a) main category", mh_a))
    out("   " + contact_line("(b) main or alternates", mh_b))
    out("   breakdown by main category:")
    out(f"     {'category':<40} {'(a)':>5} {'(b) via alternates only':>24}")
    extra_b = [r for r in mh_b if r["cat"] not in mh_set]
    for c in MENTAL_HEALTH_CATEGORIES:
        alt_only = sum(1 for r in extra_b if c in r["alts"])
        out(f"     {c:<40} {sum(1 for r in mh_a if r['cat'] == c):>5} {alt_only:>24}")
    out("   main categories of the extra (b) records: " +
        ", ".join(f"{k}={v}" for k, v in Counter(r["cat"] for r in extra_b).most_common(10)))
    out("")
    out("   reported separately (NOT in numbers above), main category only:")
    for c in SEPARATE_CATEGORIES:
        out("   " + contact_line(c, [r for r in recs if r["cat"] == c]))

    # 7 ---------------------------------------------------------------
    header(f"7. OVERLAP WITH YOUR GOOGLE DATA ({XLSX})")
    out("   domain = lowercase, no http/https, no www, no path. Social/directory domains from")
    out("   section 3 are ignored on BOTH sides (otherwise every facebook.com link would 'match').")
    out("   phone  = digits only, last 9 digits (so +61 2 6282 8266 == (02) 6282 8266).")
    out("   NOTE: several businesses can share one domain (e.g. a government health site), so a")
    out("   domain match means 'same website', not always 'same exact clinic'.")

    ov_by_dom, ov_by_phone = {}, {}
    for r in recs:
        for d in real_domains(r["websites"]):
            ov_by_dom.setdefault(d, []).append(r)
        for p in {phone_key(x) for x in r["phones"]} - {""}:
            ov_by_phone.setdefault(p, []).append(r)

    gs = google_in_bbox
    out("")
    out(f"   7a) Google businesses inside Canberra bbox (unique): {len(gs)}")
    g_own = [g for g in gs if normalize_domain(g["website"]) and not is_excluded_domain(normalize_domain(g["website"]))]
    g_ph = [g for g in gs if phone_key(g["phone"])]
    out(f"       with an own-website domain: {len(g_own)}   with a usable phone: {len(g_ph)}")
    by_dom = [g for g in g_own if normalize_domain(g["website"]) in ov_by_dom]
    by_phone = [g for g in g_ph if phone_key(g["phone"]) in ov_by_phone]
    dom_ids = {id(g) for g in by_dom}
    ph_ids = {id(g) for g in by_phone}
    either = dom_ids | ph_ids
    out(f"       found in Overture BY DOMAIN: {len(by_dom)} of {len(g_own)} with domain "
        f"({pct(len(by_dom), len(g_own))}); of all {len(gs)}: {pct(len(by_dom), len(gs))}")
    out(f"       found in Overture BY PHONE:  {len(by_phone)} of {len(g_ph)} with phone "
        f"({pct(len(by_phone), len(g_ph))}); of all {len(gs)}: {pct(len(by_phone), len(gs))}")
    out(f"       found by domain OR phone:    {len(either)} of {len(gs)} ({pct(len(either), len(gs))})")
    out(f"       found by BOTH:               {len(dom_ids & ph_ids)}")
    out(f"       NOT found by either:         {len(gs) - len(either)} ({pct(len(gs) - len(either), len(gs))})")
    out("")
    out("       10 domain-matched examples (Google name -> Overture name [category] | domain):")
    for g in random.Random(42).sample(by_dom, min(10, len(by_dom))):
        o = ov_by_dom[normalize_domain(g["website"])][0]
        out(f"       - {g['name']} -> {o['name']} [{o['cat']}] | {normalize_domain(g['website'])}")
    out("       10 phone-matched examples (Google name -> Overture name [category] | phone):")
    for g in random.Random(42).sample(by_phone, min(10, len(by_phone))):
        o = ov_by_phone[phone_key(g["phone"])][0]
        out(f"       - {g['name']} -> {o['name']} [{o['cat']}] | {g['phone']}")
    missing_g = [g for g in gs if id(g) not in either]
    out("       10 Google businesses NOT found in Overture (name | website | phone):")
    for g in random.Random(42).sample(missing_g, min(10, len(missing_g))):
        out(f"       - {g['name']} | {g['website'] or '-'} | {g['phone'] or '-'}")

    # 7b: Overture mental-health records that are NOT in the Google data (whole Google file)
    g_all_doms = {normalize_domain(g["website"]) for g in google_all} - {""}
    g_all_doms = {d for d in g_all_doms if not is_excluded_domain(d)}
    g_all_phones = {phone_key(g["phone"]) for g in google_all} - {""}
    out("")
    out(f"   7b) Overture mental-health records NOT in your Google data (compared with ALL "
        f"{len(google_all)} Google rows, not only the bbox,")
    out("       so a clinic whose Google pin is just outside the box is not counted as new):")
    new_by_label = {}
    for label, group in (("(a) main category", mh_a), ("(b) main or alternates", mh_b)):
        no_keys, in_google, new = [], [], []
        new_by_label[label] = new
        for r in group:
            doms = set(real_domains(r["websites"]))
            phs = {phone_key(x) for x in r["phones"]} - {""}
            if not doms and not phs:
                no_keys.append(r)
            elif (doms & g_all_doms) or (phs & g_all_phones):
                in_google.append(r)
            else:
                new.append(r)
        out(f"       {label}: total={len(group)}  already in Google={len(in_google)}  "
            f"NEW={len(new)} ({pct(len(new), len(group))})  no website/phone to compare={len(no_keys)}")
        if label.startswith("(b)"):
            out("       15 NEW examples (name | website | phone | category), seed 42:")
            for r in random.Random(42).sample(new, min(15, len(new))):
                out(f"       - {r['name']} | {', '.join(r['websites'][:1]) or '-'} | "
                    f"{', '.join(r['phones'][:1]) or '-'} | {r['cat']}")

    # 8 ---------------------------------------------------------------
    header("8. EXTRA CHECKS")
    out("   8a) freshness by REAL source (main-source update_time, by year):")
    by_ds = {}
    for r in recs:
        by_ds.setdefault(r["dataset"], Counter())[(r["update_time"] or "")[:4] or "unknown"] += 1
    for ds, yc in sorted(by_ds.items(), key=lambda kv: -sum(kv[1].values())):
        out(f"       {ds:<13} n={sum(yc.values()):<6} " + ", ".join(f"{y}={c}" for y, c in sorted(yc.items())))

    out("")
    out("   8b) license of the main source:")
    for lic, c in Counter(r["license"] for r in recs).most_common():
        out(f"       {lic or '(empty)':<25} {c:>6} ({pct(c, total)})")

    out("")
    out("   8c) quality by confidence bucket (business-like records):")
    out(f"       {'bucket':<10} {'records':>8} {'own web':>8} {'phone':>8} {'email':>8}")
    for lo, hi in bins:
        grp = [r for r in biz if r["conf"] is not None and lo <= r["conf"] < hi]
        n = len(grp)
        out(f"       {lo:.1f}-{min(hi, 1.0):.1f}    {n:>8} "
            f"{pct(sum(1 for r in grp if real_domains(r['websites'])), n):>8} "
            f"{pct(sum(1 for r in grp if r['phones']), n):>8} "
            f"{pct(sum(1 for r in grp if r['emails']), n):>8}")

    out("")
    phone_only = [r for r in biz if r["phones"] and not real_domains(r["websites"]) and not r["emails"]]
    out(f"   8d) phone-only business-like records (phone, but no own website and no email): "
        f"{len(phone_only)} of {nb} ({pct(len(phone_only), nb)})")
    out("       20 random examples (name | phone | category | source | social link if any):")
    for r in random.Random(42).sample(phone_only, min(20, len(phone_only))):
        out(f"       - {r['name']} | {r['phones'][0]} | {r['cat']} | {r['dataset']} | "
            f"{', '.join(r['websites'][:1]) or '-'}")

    out("")
    meta = [r for r in recs if r["dataset"] == "meta"]
    out(f"   8e) 20 random 'meta' (Facebook-sourced) records out of {len(meta)}:")
    for r in random.Random(42).sample(meta, min(20, len(meta))):
        out(f"       - {r['name']} [{r['cat']}] conf={r['conf']:.2f} | web={', '.join(r['websites'][:1]) or '-'} | "
            f"phone={', '.join(r['phones'][:1]) or '-'} | email={', '.join(r['emails'][:1]) or '-'}")

    # 9 ---------------------------------------------------------------
    header(f"9. SPOT-CHECK FILE: {CSV_OUT}")
    new_mh = new_by_label["(b) main or alternates"]
    with open(CSV_OUT, "w", encoding="utf-8-sig", newline="") as fh:  # utf-8-sig so Excel shows names right
        w = csv.writer(fh)
        w.writerow(["name", "address", "phone", "website", "email", "real_source", "confidence",
                    "taxonomy_primary"])
        for r in sorted(new_mh, key=lambda x: x["name"].lower()):
            w.writerow([r["name"], r["address"], "; ".join(r["phones"]), "; ".join(r["websites"]),
                        "; ".join(r["emails"]), r["dataset"],
                        f"{r['conf']:.2f}" if r["conf"] is not None else "", r["cat"]])
    n = len(new_mh)
    out(f"   rows written: {n} (the 'NEW' mental-health records from 7b)")
    out(f"   with website (any): {sum(1 for r in new_mh if r['websites'])} ({pct(sum(1 for r in new_mh if r['websites']), n)})")
    out(f"   with website (own): {sum(1 for r in new_mh if real_domains(r['websites']))} ({pct(sum(1 for r in new_mh if real_domains(r['websites'])), n)})")
    out(f"   with phone:         {sum(1 for r in new_mh if r['phones'])} ({pct(sum(1 for r in new_mh if r['phones']), n)})")
    out(f"   with email:         {sum(1 for r in new_mh if r['emails'])} ({pct(sum(1 for r in new_mh if r['emails']), n)})")
    out(f"   with all three (own website + phone + email): "
        f"{sum(1 for r in new_mh if real_domains(r['websites']) and r['phones'] and r['emails'])}")
    out("   by real source: " + ", ".join(f"{k}={v}" for k, v in Counter(r["dataset"] for r in new_mh).most_common()))

    # 10 --------------------------------------------------------------
    header("10. MATCHING SAFETY (Google businesses inside Canberra bbox vs Overture)")
    g_dom_count = Counter(normalize_domain(g["website"]) for g in g_own)
    shared = {}
    for g in by_dom:
        d = normalize_domain(g["website"])
        if len(ov_by_dom[d]) > 1 or g_dom_count[d] > 1:
            shared[d] = (len(ov_by_dom[d]), g_dom_count[d])
    from_shared = [g for g in by_dom if normalize_domain(g["website"]) in shared]
    out("   Domains that matched but are SHARED (more than one Overture record and/or more than one")
    out("   Google business in the bbox use the same domain):")
    out(f"     {'domain':<42} {'Overture recs':>13} {'Google rows':>11}  Overture names (up to 3)")
    for d, (oc, gc) in sorted(shared.items(), key=lambda kv: -(kv[1][0] + kv[1][1])):
        names = "; ".join(r["name"] for r in ov_by_dom[d][:3])
        out(f"     {d:<42} {oc:>13} {gc:>11}  {names}")
    out(f"   shared domains: {len(shared)}")
    out(f"   of the {len(by_dom)} 'found by domain' matches, from shared domains: {len(from_shared)}")
    out(f"   ... from unique (1 Overture record + 1 Google row) domains: {len(by_dom) - len(from_shared)}")

    safe_dom_ids = {id(g) for g in by_dom if normalize_domain(g["website"]) not in shared}
    strict = ph_ids | safe_dom_ids
    phone_shared = sum(1 for g in by_phone if len(ov_by_phone[phone_key(g["phone"])]) > 1)
    out("")
    out("   Re-report 'found in Overture' (phone first; domain only if unique on both sides):")
    out(f"     OLD (domain OR phone, any domain):        {len(either)} of {len(gs)} ({pct(len(either), len(gs))})")
    out(f"     NEW (phone, or unique-domain only):       {len(strict)} of {len(gs)} ({pct(len(strict), len(gs))})")
    out(f"        of which by phone:                     {len(ph_ids)}")
    out(f"        added by unique domain (no phone match): {len(safe_dom_ids - ph_ids)}")
    out(f"     NOT found (new method):                   {len(gs) - len(strict)} ({pct(len(gs) - len(strict), len(gs))})")
    out(f"   (info) phone matches where the phone belongs to >1 Overture record: {phone_shared}")

    # 11 --------------------------------------------------------------
    header("11. GOOGLE ROWS OUTSIDE AUSTRALIA (evidence only, nothing deleted)")
    oa = [g for g in google_all if not (-44 <= g["lat"] <= -10 and 112 <= g["lng"] <= 154)]
    out(f"   rows outside Australia box (lat -44..-10, lng 112..154): {len(oa)} of {len(google_all)}")
    out("   search-point columns used: search_postcode, search_place, state (+ search_lat/search_lng)")

    def sp(g):
        c = g["cols"]
        return (c["search_postcode"], c["search_place"], c["state"])

    all_sp = Counter(sp(g) for g in google_all)
    oa_sp = Counter(sp(g) for g in oa)
    out(f"   distinct search points in whole file:          {len(all_sp)}")
    out(f"   distinct search points that produced these rows: {len(oa_sp)}")
    out("   top 10 search points (postcode | place | state):  out-of-AU rows / all rows from that point")
    for k, c in oa_sp.most_common(10):
        sample = next(g for g in oa if sp(g) == k)["cols"]
        out(f"     {k[0]:<6} | {k[1]:<28} | {k[2]:<4}  {c:>4} / {all_sp[k]:<4} "
            f"(search at {sample['search_lat']}, {sample['search_lng']})")
    top10 = sum(c for _, c in oa_sp.most_common(10))
    out(f"   top 10 search points account for {top10} of {len(oa)} rows ({pct(top10, len(oa))})")
    out(f"   search points with exactly 1 such row: {sum(1 for c in oa_sp.values() if c == 1)}")
    out("   'found_from' among out-of-AU rows: " + ", ".join(f"{k or '(empty)'}={v}" for k, v in Counter(g['cols']['found_from'] for g in oa).most_common()))
    out("   'found_from' among ALL rows:       " + ", ".join(f"{k or '(empty)'}={v}" for k, v in Counter(g['cols']['found_from'] for g in google_all).most_common()))
    out("   'keyword' among out-of-AU rows:    " + ", ".join(f"{k or '(empty)'}={v}" for k, v in Counter(g['cols']['keyword'] for g in oa).most_common(5)))
    out("   where the businesses are (lat/lng rounded to whole degrees):")
    for (la, lo), c in Counter((round(g["lat"]), round(g["lng"])) for g in oa).most_common(8):
        out(f"     around ({la}, {lo}): {c}")
    dists = [to_float(g["cols"]["distance_km"]) for g in oa if to_float(g["cols"]["distance_km"]) is not None]
    if dists:
        out(f"   distance_km of these rows: min={min(dists):.0f}  median={statistics.median(dists):.0f}  max={max(dists):.0f}")
    out("   10 example rows (seed 42): business_name | listing_url | search_place | business_lat | business_lng")
    for g in random.Random(42).sample(oa, min(10, len(oa))):
        out(f"     - {g['name']} | {g['cols']['listing_url']} | {g['cols']['search_place']} | {g['lat']} | {g['lng']}")

    with open(OUTPUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(_lines) + "\n")
    print(f"\nSaved: {OUTPUT}")


if __name__ == "__main__":
    main()
