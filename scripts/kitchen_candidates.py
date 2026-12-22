"""
kitchen_candidates.py - READ-ONLY look at "kitchen renovation" type businesses in places_canberra.parquet.

    python kitchen_candidates.py --discover   -> steps 1-2 (category list + name search); writes
                                                 kitchen_discovery_output.txt
    python kitchen_candidates.py --view       -> builds kitchen_overture_view.xlsx with the approved tiers

Uses DuckDB on the local parquet file only (no network). Never modifies any input file.
"""

import os
import random
import re
import sys

import duckdb

from analyze_places import NON_BUSINESS_CATEGORIES, real_domains  # approved list + domain rules

# Project folder = the folder above scripts/. Paths below are relative to it, so the script works
# from wherever it is started (folder layout: docs/MOVES.md).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARQUET = os.path.join(ROOT, "data", "overture", "places_canberra.parquet").replace("\\", "/")
DISCOVERY_OUT = os.path.join(ROOT, "data", "reports", "kitchen_discovery_output.txt")
VIEW_XLSX = os.path.join(ROOT, "data", "reports", "kitchen_overture_view.xlsx")

# ---------------------------------------------------------------- approved tiers (2026-12-18)
# Tiers 1-3: taxonomy.primary OR taxonomy.alternates is one of these categories
TIER1_CORE = ["kitchen_remodeling", "kitchen_and_bath_store", "bathroom_remodeling",
              "countertop_installation", "cabinet_sales_service", "altering_and_remodeling_contractor",
              "carpenter", "tiling", "flooring_contractor"]
TIER2_BROAD_BUILDERS = ["builder", "building_contractor", "building_or_construction_service",
                        "contractor", "handyman"]
TIER3_OPTIONAL_TRADES = ["interior_design", "home_improvement_store", "plumbing", "electrician", "painting"]
CATEGORY_TIERS = {1: TIER1_CORE, 2: TIER2_BROAD_BUILDERS, 3: TIER3_OPTIONAL_TRADES}

# Tier 4: names.primary contains any of these (case-insensitive, anywhere in the name)
TIER4_NAME_WORDS = ["kitchen", "renovat", "remodel", "cabinet", "joinery", "bathroom", "builder", "construct"]
# Tier 5: the whole word "building" in names.primary (case-insensitive); not build/builder/builds/built
TIER5_RE = re.compile(r"\bbuilding\b", re.I)

# Tiers 4 and 5 leave out records whose taxonomy.primary is:
#   - a restaurant / cafe / food category (pattern below), or
#   - one of NAME_TIER_EXTRA_EXCLUDED, or
#   - in the approved non-business list from analyze_places.py (incl. every *_place_of_worship).
# Records with NO category are kept (the lists are category lists).
# matched as WHOLE parts of the category name (split on "_"), so "remodeling" is not "deli"
FOOD_TOKENS = {"restaurant", "cafe", "coffee", "bakery", "food", "eatery", "pizza", "sushi", "burger",
               "kebab", "dessert", "ice", "gelato", "donut", "tea", "juice", "smoothie", "deli",
               "delicatessen", "butcher", "grocery", "grocer", "caterer", "bistro", "diner", "brewery",
               "winery", "distillery", "chocolatier", "candy", "patisserie", "creperie", "noodle", "ramen",
               "dumpling", "taco", "chicken", "steakhouse", "buffet", "cafeteria", "yogurt", "pie",
               "chips", "sandwich", "bagel", "seafood"}


class _FoodMatcher:
    """Same .search() interface as a regex: True if any '_'-part of the category is a food word."""
    @staticmethod
    def search(cat):
        return any(t in FOOD_TOKENS for t in cat.split("_"))


FOOD_CATEGORY_RE = _FoodMatcher()
NAME_TIER_EXTRA_EXCLUDED = {"bar", "pub", "campus_building", "college_university", "government_office",
                            "historic_site"}


def name_tier_excluded(cat):
    if cat is None:
        return False
    return (bool(FOOD_CATEGORY_RE.search(cat)) or cat in NAME_TIER_EXTRA_EXCLUDED
            or re.search(r"(^|_)bar($|_)", cat) is not None or re.search(r"(^|_)pub($|_)", cat) is not None
            or cat in NON_BUSINESS_CATEGORIES or cat.endswith("_place_of_worship"))

CATEGORY_WORDS = ["kitchen", "renovat", "remodel", "cabinet", "joinery", "carpent", "bathroom", "bath",
                  "builder", "building", "contractor", "home_improvement", "handyman", "interior",
                  "flooring", "tiling", "plumb", "electric", "paint", "countertop", "stone", "furniture",
                  "appliance"]
NAME_WORDS = ["kitchen", "renovat", "remodel", "cabinet", "joinery", "bathroom", "bath", "builder",
              "build", "construct", "interior"]

_lines = []


def out(text=""):
    _lines.append(str(text))
    print(text)


def connect():
    con = duckdb.connect()
    con.execute(f"CREATE VIEW p AS SELECT * FROM read_parquet('{PARQUET}')")
    return con


def schema_check(con):
    out("=== SCHEMA CHECK ===")
    schema = {r[0]: r[1] for r in con.execute("DESCRIBE p").fetchall()}
    need = {"taxonomy": ["primary", "alternates"], "names": ["primary"], "websites": [], "phones": [],
            "emails": [], "sources": [], "addresses": [], "confidence": [], "id": []}
    ok = True
    for col, fields in need.items():
        if col not in schema:
            out(f"   {col}: MISSING")
            ok = False
            continue
        missing = [f for f in fields if f'"{f}"' not in schema[col] and f" {f} " not in schema[col]
                   and f"({f} " not in schema[col]]
        out(f"   {col}: FOUND  {schema[col][:90]}" + (f"   MISSING fields {missing}" if missing else ""))
        ok = ok and not missing
    if not ok:
        out("STOP: schema is not as expected.")
        sys.exit(2)


def like_any(expr, words):
    return "(" + " OR ".join(f"{expr} ILIKE '%{w}%'" for w in words) + ")"


def discover():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    con = connect()
    schema_check(con)
    total = con.execute("SELECT count(*) FROM p").fetchone()[0]
    out(f"   total records: {total}")

    # 1 ------------------------------------------------------------------
    out("")
    out("=== 1. CATEGORY DISCOVERY ===")
    out("   words: " + ", ".join(CATEGORY_WORDS))
    out("   'as primary' = records whose taxonomy.primary is this category;")
    out("   'in alternates' = records listing it in taxonomy.alternates; 'either' = primary OR alternates.")
    rows = con.execute(f"""
        WITH cats AS (
            SELECT taxonomy."primary" AS c FROM p WHERE taxonomy."primary" IS NOT NULL
            UNION
            SELECT unnest(taxonomy.alternates) AS c FROM p WHERE taxonomy.alternates IS NOT NULL
        ),
        matched AS (SELECT DISTINCT c FROM cats WHERE {like_any('c', CATEGORY_WORDS)})
        SELECT m.c,
               (SELECT count(*) FROM p WHERE taxonomy."primary" = m.c) AS as_primary,
               (SELECT count(*) FROM p WHERE list_contains(taxonomy.alternates, m.c)) AS in_alternates,
               (SELECT count(*) FROM p WHERE taxonomy."primary" = m.c
                                         OR list_contains(taxonomy.alternates, m.c)) AS either
        FROM matched m
        ORDER BY either DESC, m.c
    """).fetchall()
    out(f"   {'category':<45} {'as primary':>10} {'in alternates':>13} {'either':>7}  matched word(s)")
    for c, a, b, e in rows:
        words = ",".join(w for w in CATEGORY_WORDS if w in c.lower())
        out(f"   {c:<45} {a:>10} {b:>13} {e:>7}  {words}")
    out(f"   distinct categories matched: {len(rows)}")

    # 2 ------------------------------------------------------------------
    out("")
    out("=== 2. NAME SEARCH ===")
    out("   words (case-insensitive, anywhere in names.primary): " + ", ".join(NAME_WORDS))
    name_where = like_any('names."primary"', NAME_WORDS)
    n = con.execute(f"SELECT count(*) FROM p WHERE {name_where}").fetchone()[0]
    out(f"   name-matched records: {n}")
    out("   records per name word (a record can match several words):")
    for w in NAME_WORDS:
        c = con.execute(f"SELECT count(*) FROM p WHERE names.\"primary\" ILIKE '%{w}%'").fetchone()[0]
        out(f"     {w:<10} {c}")
    out("")
    out("   TOP 30 categories (taxonomy.primary) among name-matched records:")
    for c, k in con.execute(f"""
            SELECT coalesce(taxonomy."primary", '(no category)'), count(*) FROM p
            WHERE {name_where} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 30""").fetchall():
        flag = "" if any(w in c.lower() for w in CATEGORY_WORDS) else "   <- not caught by the category words"
        out(f"     {c:<45} {k:>5}{flag}")

    recs = con.execute(f"""
        SELECT names."primary", taxonomy."primary", websites, phones FROM p WHERE {name_where}
        ORDER BY id""").fetchall()
    out("")
    out("   20 random name-matched examples (seed 42): name | category | website | phone")
    for name, cat, webs, phones in random.Random(42).sample(recs, min(20, len(recs))):
        out(f"     - {name} | {cat or '-'} | {(webs or ['-'])[0]} | {(phones or ['-'])[0]}")

    with open(DISCOVERY_OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(_lines) + "\n")
    print(f"\nSaved: {DISCOVERY_OUT}")


# ---------------------------------------------------------------- Excel view
VIEW_COLUMNS = ["tiers", "matched via", "name", "category", "alternate categories", "address", "locality",
                "postcode", "region", "phone(s)", "website(s)", "email(s)", "socials", "brand name",
                "confidence", "real source", "source update_time", "source license", "latitude",
                "longitude", "id"]


def load_records(con):
    rows = con.execute("""
        SELECT id, names."primary", taxonomy."primary", taxonomy.alternates, addresses, phones, websites,
               emails, socials, brand.names."primary", confidence, sources,
               (bbox.ymin + bbox.ymax) / 2 AS lat, (bbox.xmin + bbox.xmax) / 2 AS lng
        FROM p
    """).fetchall()
    recs = []
    for (pid, name, cat, alts, addrs, phones, webs, emails, socials, brand, conf, sources, lat, lng) in rows:
        a = (addrs or [{}])[0] or {}
        src = next((s for s in (sources or []) if s.get("property") == ""), None) or {}
        recs.append({"id": pid, "name": (name or "").strip(), "cat": cat, "alts": alts or [],
                     "freeform": a.get("freeform"), "locality": a.get("locality"),
                     "postcode": a.get("postcode"), "region": a.get("region"),
                     "phones": [x for x in (phones or []) if x], "websites": [x for x in (webs or []) if x],
                     "emails": [x for x in (emails or []) if x], "socials": [x for x in (socials or []) if x],
                     "brand": brand, "conf": conf, "source": src.get("dataset"),
                     "update_time": src.get("update_time"), "license": src.get("license"),
                     "lat": lat, "lng": lng})
    return recs


def assign_tiers(r):
    """Returns (tiers set, {tier: 'primary'|'alternate'} for tiers 1-3, matched Tier-4 words)."""
    tiers, via = set(), {}
    for t, cats in CATEGORY_TIERS.items():
        if r["cat"] in cats:
            tiers.add(t)
            via[t] = "primary"
        elif any(a in cats for a in r["alts"]):
            tiers.add(t)
            via[t] = "alternate"
    words = []
    if r["name"] and not name_tier_excluded(r["cat"]):
        low = r["name"].lower()
        words = [w for w in TIER4_NAME_WORDS if w in low]
        if words:
            tiers.add(4)
        if TIER5_RE.search(r["name"]):
            tiers.add(5)
    return tiers, via, words


def via_text(via, only_tier=None):
    if only_tier is not None:
        return via.get(only_tier)
    if not via:
        return None
    vals = set(via.values())
    if len(vals) == 1:
        return vals.pop()
    return "; ".join(f"{t}:{v}" for t, v in sorted(via.items()))


def row_values(r, tiers, via, only_tier=None):
    j = lambda xs: "; ".join(xs) if xs else None  # noqa: E731
    return [",".join(str(t) for t in sorted(tiers)), via_text(via, only_tier), r["name"] or None, r["cat"],
            j(r["alts"]), r["freeform"], r["locality"], r["postcode"], r["region"], j(r["phones"]),
            j(r["websites"]), j(r["emails"]), j(r["socials"]), r["brand"], r["conf"], r["source"],
            r["update_time"], r["license"], r["lat"], r["lng"], r["id"]]


def build_view():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        import openpyxl
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("STOP: openpyxl is not installed. (Ask before installing; a CSV fallback can be written instead.)")
        sys.exit(3)
    if os.path.exists(VIEW_XLSX):
        print(f"STOP: {VIEW_XLSX} already exists - not overwriting it.")
        sys.exit(2)

    con = connect()
    schema_check(con)
    recs = load_records(con)

    members = []  # (record, tiers, via, words)
    for r in recs:
        tiers, via, words = assign_tiers(r)
        if tiers:
            members.append((r, tiers, via, words))
    members.sort(key=lambda m: (",".join(str(t) for t in sorted(m[1])), (m[0]["name"] or "").lower()))

    def stats(group):
        n = len(group)
        w = sum(1 for r in group if real_domains(r["websites"]))
        ph = sum(1 for r in group if r["phones"])
        em = sum(1 for r in group if r["emails"])
        pc = lambda x: round(100.0 * x / n, 1) if n else None  # noqa: E731
        return [n, w, pc(w), ph, pc(ph), em, pc(em)]

    groups = [(f"Tier {t}", [m[0] for m in members if t in m[1]]) for t in range(1, 6)]
    groups.append(("Main union (Tiers 1+2+4)", [m[0] for m in members if m[1] & {1, 2, 4}]))
    groups.append(("Union of all tiers (1-5)", [m[0] for m in members]))

    def clean(v):
        return ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v

    wb = openpyxl.Workbook()
    bold = Font(bold=True)

    def finish(ws, ncols):
        for c in ws[1]:
            c.font = bold
        ws.freeze_panes = "A2"
        if ws.max_row >= 1:
            ws.auto_filter.ref = f"A1:{get_column_letter(ncols)}{max(ws.max_row, 1)}"
        for i in range(1, ncols + 1):
            letter = get_column_letter(i)
            longest = max((len(str(c.value)) for c in ws[letter] if c.value is not None), default=8)
            ws.column_dimensions[letter].width = min(max(longest + 2, 8), 50)

    # Summary
    ws = wb.active
    ws.title = "Summary"
    head = ["group", "records", "with website (own)", "% website", "with phone", "% phone",
            "with email", "% email"]
    ws.append(head)
    summary_rows = [[label] + stats(g) for label, g in groups]
    for row in summary_rows:
        ws.append(row)
    ws.append([])
    ws.append(["Tier 4 - records per name word (a record can match several words)"])
    ws.cell(ws.max_row, 1).font = bold
    word_counts = [(w, sum(1 for m in members if w in m[3])) for w in TIER4_NAME_WORDS]
    ws.append(["name word", "records"])
    for c in ws[ws.max_row]:
        c.font = bold
    for w, c in word_counts:
        ws.append([w, c])
    ws.append([])
    ws.append(["Rules used"])
    ws.cell(ws.max_row, 1).font = bold
    excluded_food = sorted({r["cat"] for r in recs if r["cat"] and name_tier_excluded(r["cat"])
                            and FOOD_CATEGORY_RE.search(r["cat"])})
    rules = [
        ("Tier 1 core (primary or alternate category)", ", ".join(TIER1_CORE)),
        ("Tier 2 broad builders (primary or alternate)", ", ".join(TIER2_BROAD_BUILDERS)),
        ("Tier 3 optional trades (primary or alternate)", ", ".join(TIER3_OPTIONAL_TRADES)),
        ("Tier 4 name words (anywhere, case-insensitive)", ", ".join(TIER4_NAME_WORDS)),
        ("Tier 5", 'whole word "building" in the name (case-insensitive)'),
        ("Tiers 4-5 excluded categories", "food/restaurant/cafe pattern, bar/pub (incl. *_bar), "
         + ", ".join(sorted(NAME_TIER_EXTRA_EXCLUDED)) + ", plus the approved non-business list from "
         "analyze_places.py (incl. every *_place_of_worship). Records with no category are kept."),
        ("Food categories excluded (found in this data)", ", ".join(excluded_food)),
        ("Website counted as own", "after removing social/directory domains (same list as analyze_places.py, "
         "incl. facebook, instagram, wikipedia, linkedin, yalwa.com.au, au.localize123.com)"),
        ("Latitude/longitude", "midpoint of the record's bbox (geometry column not used: spatial extension "
         "is not available on this PC)"),
    ]
    for k, v in rules:
        ws.append([k, v])
    finish(ws, len(head))
    ws.column_dimensions["B"].width = 50

    sheet_rows = {}

    def data_sheet(title, items, only_tier=None):
        s = wb.create_sheet(title)
        s.append(VIEW_COLUMNS)
        for r, tiers, via, _ in items:
            s.append([clean(v) for v in row_values(r, tiers, via, only_tier)])
        finish(s, len(VIEW_COLUMNS))
        sheet_rows[title] = len(items)

    data_sheet("All records", members)
    for t in range(1, 6):
        data_sheet(f"Tier {t}", [m for m in members if t in m[1]], only_tier=t if t <= 3 else None)

    try:
        wb.save(VIEW_XLSX)
    except PermissionError as e:
        print(f"STOP: cannot write {VIEW_XLSX} (is it open in Excel?): {e}")
        sys.exit(3)

    print(f"\nSaved: {os.path.abspath(VIEW_XLSX)}")
    print("\nRows per sheet (excluding header):")
    print(f"   Summary: {len(summary_rows)} group rows + {len(word_counts)} word rows + {len(rules)} rule rows")
    for k, v in sheet_rows.items():
        print(f"   {k}: {v}")
    print("\nSummary sheet:")
    print(f"   {'group':<28} {'records':>7} {'website':>8} {'%':>6} {'phone':>6} {'%':>6} {'email':>6} {'%':>6}")
    for row in summary_rows:
        print(f"   {row[0]:<28} {row[1]:>7} {row[2]:>8} {str(row[3]):>6} {row[4]:>6} {str(row[5]):>6} "
              f"{row[6]:>6} {str(row[7]):>6}")
    print("   Tier 4 per name word: " + ", ".join(f"{w}={c}" for w, c in word_counts))
    for k, v in rules:
        print(f"   {k}: {v}")
    print("\nFirst 5 rows of 'All records':")
    for r, tiers, via, _ in members[:5]:
        print("   " + " | ".join("" if v is None else str(v) for v in row_values(r, tiers, via)))


if __name__ == "__main__":
    if "--discover" in sys.argv:
        discover()
    elif "--view" in sys.argv:
        build_view()
    else:
        print("Use --discover or --view.")
