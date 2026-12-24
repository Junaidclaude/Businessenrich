"""
Build the category merge workbook for review (READ-ONLY: no database, no change to the input files).

Input : data/categories/google-business-profile-categories.xlsx   (your base list: Business Category | Business Subcategory | Keywords)
        data/overture/overture_taxonomy/2026-09-23.0_taxonomy.csv  (official Overture categories)
Output: data/categories/category_list_final.xlsx  (never overwrites: _2, _3 ...)

Sheet 1  "1 Your categories"  : your list + IDs (C01 business category, G0001 subcategory), keywords (default = subcategory),
                                Overture IDs that match by name, Overture IDs added as same intent, note
Sheet 2  "2 Final merged"     : your categories + new ones from Overture (O0001 ...), grouped like your file
Sheet 3  "3 Overture check"   : every official Overture category and what happened to it

Matching (per Overture category, in this order):
  1 match        same words as one of your keywords (case, plural, & / and, UK/US spelling ignored)
  2 same intent  different words, same meaning by simple rules (see same_intent) -> added to that row's keywords
  3 new          no match; goes under your Business Category that its Overture parent matched,
  4 new group    or, if no parent matched, under a new Business Category (the Overture group name)
The rules are simple word rules, not AI: please check sheet 1/3 before anything is updated.
"""
import csv
import datetime as dt
import os
import re
import sys
from collections import defaultdict

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAT_DIR = os.path.join(ROOT, "data", "categories")
BASE = os.path.join(CAT_DIR, "google-business-profile-categories.xlsx")
TAX = os.path.join(ROOT, "data", "overture", "overture_taxonomy", "2026-09-23.0_taxonomy.csv")

STOP = {"and", "or", "of", "the", "for", "a", "an", "in", "on", "to", "with"}
SPELL = {"centre": "center", "jewellery": "jewelry", "tyre": "tire", "tyres": "tires", "colour": "color",
         "organisation": "organization", "organisations": "organizations", "theatre": "theater",
         "paediatric": "pediatric", "orthopaedic": "orthopedic", "anaesthesiologist": "anesthesiologist",
         "practise": "practice", "licence": "license", "aluminium": "aluminum", "grey": "gray",
         "programme": "program", "storey": "story", "doughnut": "donut", "chemist": "pharmacy",
         "shop": "store", "shops": "store", "takeaway": "takeout", "motorcycle": "motorbike", "cosmetic": "beauty"}
# words that only say "a business that does X": dropping them does not change the meaning
GENERIC = {"service", "company", "business", "agency", "provider", "contractor", "firm", "specialist",
           "professional", "establishment", "general", "other", "local"}
# words that say WHAT KIND of place it is: two names with different place words are different things
TYPE = {"store", "center", "clinic", "farm", "studio", "office", "school", "restaurant", "bar", "club", "rental",
        "repair", "manufacturer", "supplier", "wholesaler", "dealer", "museum", "hospital", "park", "salon", "venue",
        "factory", "market", "academy", "garage", "hotel", "theater", "gallery", "pharmacy", "lab", "laboratory",
        "station", "camp", "gym", "spa", "cafe", "pub", "agent", "broker",
        "consultant", "installer", "builder", "designer", "planner", "maker", "shop"}

# which of YOUR business categories each Overture group (level 1) belongs to; None = new business category
# with the Overture group's own name. Only used for Overture categories that did not match one of your rows.
GROUP_HOME = {
    "arts_and_entertainment > event_venue": "Events and Event Planning",
    "community_and_government > public_utility": "Utility",
    "food_and_drink > restaurant": "Food Services", "food_and_drink > casual_eatery": "Food Services",
    "lifestyle_services > animal_or_pet_service": "Pet Services and Pest Control",
    "lifestyle_services > personal_or_beauty_service": "Beauty and Personal Care",
    "lifestyle_services > food_service": "Food Services",
    "services_and_business > agricultural_service": "Agriculture",
    "services_and_business > b2b_service": "Business Service",
    "services_and_business > building_or_construction_service": "Construction and Home Improvement",
    "services_and_business > corporate_or_business_office": "Business Service",
    "services_and_business > design_service": "Engineering, Interior Decoration and Architects",
    "services_and_business > event_or_party_service": "Events and Event Planning",
    "services_and_business > financial_service": "Financial",
    "services_and_business > home_service": "Home Service",
    "services_and_business > housing_or_property_service": "Real Estate",
    "services_and_business > industrial_facility_or_service": "Manufacturing",
    "services_and_business > laundry_service": "Laundry and Dry Cleaning",
    "services_and_business > legal_service": "Legal Services",
    "services_and_business > media_service": "Media",
    "services_and_business > printing_service": "Stationery and Office Supplies",
    "services_and_business > professional_service": "Professional Service",
    "services_and_business > real_estate_service": "Real Estate",
    "services_and_business > rental_service": "Rental",
    "services_and_business > security_service": "Business Service",
    "services_and_business > shipping_or_delivery_service": "Shipping and Freight",
    "services_and_business > storage_facility": "Moving and Storage",
    "services_and_business > technical_service": "Hardware, Electronics and Repair",
    "services_and_business > telecommunications_service": "Wireless and Telecommunication",
    "services_and_business > utility_energy_infrastructure": "Utility",
    "shopping > convenience_store": "Supermarkets and Groceries",
    "shopping > department_store": "Shopping Center/ Shops", "shopping > discount_store": "Shopping Center/ Shops",
    "shopping > superstore": "Shopping Center/ Shops", "shopping > warehouse_club_store": "Shopping Center/ Shops",
    "shopping > shopping_mall": "Shopping Center/ Shops", "shopping > kiosk": "Shopping Center/ Shops",
    "shopping > shopping_service": "Shopping Center/ Shops", "shopping > specialty_store": "Shopping Center/ Shops",
    "shopping > market": "Flea Markets",
    "shopping > fashion_and_apparel_store": "Fashion, Clothing and Accessories",
    "shopping > food_and_beverage_store": "Food and Beverage",
    "shopping > second_hand_store": "Vintage and Thrift",
    "shopping > vehicle_dealer": "Automotive Dealer",
    "sports_and_recreation > recreational_equipment_rental": "Rental",
    "travel_and_transportation > air_transport_facility_or_service": "Airport, Airlines and Aviation Services",
    "travel_and_transportation > ground_transport_facility_or_service": "Public Transportation",
    "travel_and_transportation > parking": "Parking",
    "travel_and_transportation > transport_interchange": "Transport Hubs",
    "travel_and_transportation > vehicle_service": "Maintenance and Repair",
    "travel_and_transportation > water_transport_facility_or_service": "Ships and Boats",
}
# the Overture main groups themselves (level 0) that would otherwise be a business category with one row
ROOT_HOME = {"food_and_drink": "Food Services", "shopping": "Shopping Center/ Shops",
             "lifestyle_services": "Beauty and Personal Care", "travel_and_transportation": "Transportation Company and Services",
             "health_care": "Medical Service", "sports_and_recreation": "Sport or Fitness Facility"}
# new business categories that join several small Overture groups under one name
ROOT_AS_ONE = {"lodging": "Lodging", "geographic_entities": "Geographic Entities (not businesses)"}


def stem(w):
    w = SPELL.get(w, w)
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and re.search(r"(ss|x|ch|sh)es$", w):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not re.search(r"(ss|us|is)$", w):
        return SPELL.get(w[:-1], w[:-1])
    return w


def root(w):
    """second, rougher stem: plumber / plumbing -> plumb, dentist / dentistry -> dent"""
    for suf in ("istry", "ering", "ing", "ery", "ist", "ian", "ers", "er", "ry", "al", "ic"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


from functools import lru_cache


@lru_cache(maxsize=None)
def toks(s):
    return tuple(_toks(s))


def _toks(s):
    s = (s or "").lower().replace("&", " and ").replace("'", "").replace("’", "")
    return [stem(t) for t in re.split(r"[^a-z0-9]+", s) if t and t not in STOP]


def key(s):
    return tuple(sorted(set(toks(s))))


@lru_cache(maxsize=None)
def same_intent(a, b):
    """a = Overture name, b = your keyword -> score 0..1 if they mean the same kind of business, else 0"""
    ta, tb = set(toks(a)), set(toks(b))
    if not ta or not tb:
        return 0.0
    tya, tyb = ta & TYPE, tb & TYPE
    if tya and tyb and tya != tyb:
        return 0.0                        # store vs farm, center vs store: different kind of place
    if tya and not tyb:
        return 0.0                        # Overture says what place it is, yours does not: "Law School" vs "Law firm"
    if tyb and not tya and ta & GENERIC:
        return 0.0                        # Overture only "... Service", yours a special kind: "Medical Service" vs "Medical spa"
    ra = {root(t) for t in ta - GENERIC}
    rb = {root(t) for t in tb - GENERIC}
    if not ra or not rb:
        return 0.0
    if ra == rb:
        return 0.95                       # same words once "service / company" and word endings are ignored (planning = planner)
    ra2, rb2 = {root(t) for t in ta - GENERIC - TYPE}, {root(t) for t in tb - GENERIC - TYPE}
    if ra2 and ra2 == rb2 and not tya:
        return 0.9                        # only your name adds the kind of place: "Tattoo" vs "Tattoo shop"
    # your keyword is a bit more exact (extra GENERIC/TYPE words were already removed): Overture "Tattoo" ~ "Tattoo shop"
    # but an Overture name with MORE meaning words is more specific -> not the same, it becomes a new subcategory
    if ra < rb:
        return 0.0
    j = len(ra & rb) / len(ra | rb)
    if rb < ra and len(rb) >= 2 and j >= 0.75:
        return round(0.6 + 0.3 * j, 2)    # "Fire and Water Damage Restoration" ~ "Water damage restoration"
    return 0.0


def read_base():
    ws = load_workbook(BASE, read_only=True).active
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        cat, sub, kw = [(str(x).strip() if x is not None else "") for x in (list(r) + [None] * 3)[:3]]
        if cat and sub:
            rows.append({"cat": cat, "sub": sub, "kw": kw or sub})
    return rows


def main():
    base = read_base()
    tax = list(csv.DictReader(open(TAX, encoding="utf-8-sig")))
    disp = {r["taxonomy"]: r["displayName"] for r in tax}

    # ---- IDs for your list
    cat_id = {}
    for r in base:
        cat_id.setdefault(r["cat"], f"C{len(cat_id) + 1:02d}")
    for i, r in enumerate(base, 1):
        r.update(id=f"G{i:04d}", cat_id=cat_id[r["cat"]], match=[], intent=[], intent_names=[])
    by_key = defaultdict(list)
    for r in base:
        for k in [r["sub"]] + [x.strip() for x in r["kw"].split(",")]:
            by_key[key(k)].append(r)
    cat_by_key = {key(c): c for c in cat_id}
    by_root = defaultdict(list)          # root word -> your rows that contain it (to compare only likely pairs)
    for r in base:
        for k in [r["sub"]] + [x.strip() for x in r["kw"].split(",")]:
            for w in {root(x) for x in toks(k)}:
                by_root[w].append(r)

    # ---- pass 1 + 2: match / same intent
    result = {}                           # taxonomy path -> dict
    for t in tax:
        name = t["displayName"]
        if t["taxonomy"].startswith("geographic_entities"):
            continue                      # mountains, rivers ...: not businesses, kept apart
        hits = by_key.get(key(name))
        if hits:
            r = hits[0]
            r["match"].append(t["primary"])
            result[t["taxonomy"]] = {"how": "match", "row": r, "score": 1.0}
            continue
        best, sc = None, 0.0
        cand = {id(r): r for w in {root(x) for x in toks(name)} - {root(g) for g in GENERIC} for r in by_root.get(w, [])}
        for r in cand.values():
            s = max(same_intent(name, r["sub"]), *(same_intent(name, k.strip()) for k in r["kw"].split(",")))
            if s > sc:
                best, sc = r, s
        if best:
            best["intent"].append(t["primary"])
            best["intent_names"].append(name)
            result[t["taxonomy"]] = {"how": "same intent", "row": best, "score": sc}

    # ---- pass 3 + 4: new from Overture (under the business category of the nearest matched parent, or a new one)
    new_rows, new_cats = [], {}
    gsize = defaultdict(int)
    for t in tax:
        gsize[" > ".join(t["taxonomy"].split(" > ")[:2])] += 1
    for t in sorted(tax, key=lambda x: (int(x["level"]), x["taxonomy"])):
        if t["taxonomy"] in result:
            continue
        parts = t["taxonomy"].split(" > ")
        home, via, how = None, "", "new"
        # 1. a parent below group level that has the SAME NAME as one of your rows -> that row's business category
        for k in range(len(parts) - 1, 2, -1):
            anc = " > ".join(parts[:k])
            got = result.get(anc)
            if got and got["how"] == "match":
                home, via = got["row"]["cat"], f"its Overture parent “{disp[anc]}” = your “{got['row']['sub']}”"
                break
        # 2. the fixed lists (ROOT_HOME for the 13 main groups, GROUP_HOME for the groups)
        grp_path = " > ".join(parts[:2])
        if not home and len(parts) == 1 and parts[0] in ROOT_HOME:
            home = ROOT_HOME[parts[0]]
            via = f"Overture main group “{disp[parts[0]]}” put in “{home}”"
            if home not in cat_id and home not in new_cats:
                new_cats[home] = f"C{len(cat_id) + len(new_cats) + 1:02d}"
            how = "new" if home in cat_id else "new group"
        if not home and GROUP_HOME.get(grp_path):
            home = GROUP_HOME[grp_path]
            via = f"Overture group “{disp.get(grp_path, grp_path)}” belongs to your “{home}”"
        # 3. no home in your list: new business category (Overture group name; Lodging / Geographic as one)
        if not home:
            small = len(parts) == 1 or gsize[grp_path] < 5      # tiny groups join one category per Overture main group
            grp = ROOT_AS_ONE.get(parts[0]) or (disp[parts[0]] if small else disp[grp_path])
            home, how, via = grp, "new group", f"new business category “{grp}” (not in your list)"
            if home not in cat_id and home not in new_cats:
                new_cats[home] = f"C{len(cat_id) + len(new_cats) + 1:02d}"
        assert home in cat_id or home in new_cats, home
        row = {"id": f"O{len(new_rows) + 1:04d}", "cat": home, "cat_id": cat_id.get(home) or new_cats[home],
               "sub": t["displayName"], "kw": t["displayName"], "match": [t["primary"]], "intent": [], "intent_names": [],
               "how": how, "via": via, "main": disp[parts[0]]}
        new_rows.append(row)
        result[t["taxonomy"]] = {"how": how, "row": row, "score": 0.0}

    # ---- Overture row numbers (O0001 ...) in the order of the Overture sheet (group, then name)
    def tree_key(t):
        p = t["taxonomy"].split(" > ")
        return [disp[" > ".join(p[:k + 1])].lower() for k in range(len(p))]
    tax_sorted = sorted(tax, key=tree_key)
    ovno = {t["taxonomy"]: f"O{n:04d}" for n, t in enumerate(tax_sorted, 1)}
    by_primary = {t["primary"]: t for t in tax}
    WORD = {"match": "Same", "same intent": "Similar", "new": "New", "new group": "New"}

    # ---- workbook
    bold, title_font = Font(bold=True), Font(bold=True, size=12)
    fill_t = PatternFill("solid", fgColor="EEF2FF")
    color = {"Same": "C8E6C9", "Similar": "FFF59D", "New": "BBDEFB"}
    wb = Workbook()

    def title(ws, text, ncol, fg="EEF2FF"):
        ws.append([text]); i = ws.max_row
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=ncol)
        c = ws.cell(i, 1); c.font = title_font; c.alignment = Alignment(horizontal="center")
        c.fill = PatternFill("solid", fgColor=fg)

    def paint(ws, col, word):
        ws.cell(ws.max_row, col).fill = PatternFill("solid", fgColor=color[word])

    def header(ws, cols, widths):
        ws.append(cols)
        for c in ws[1]:
            c.font = bold
        for k, w in enumerate(widths):
            ws.column_dimensions[chr(65 + k)].width = w
        ws.freeze_panes = "A2"

    # ---------- sheet 1: Google (yours), original format and order; only columns added on the right
    ws = wb.active; ws.title = "1 Google (yours)"
    header(ws, ["Business Category", "Business Subcategory", "Keywords", "Row No.", "Overture Row No.", "Match",
                "Overture name"], [40, 42, 42, 9, 16, 9, 44])
    last = None
    for r in base:
        if r["cat"] != last:
            ws.append([]); title(ws, r["cat"], 3); last = r["cat"]
        hits = [("Same", p) for p in r["match"]] + [("Similar", p) for p in r["intent"]]
        nos = ", ".join(ovno[by_primary[p]["taxonomy"]] for _, p in hits)
        words = ", ".join(dict.fromkeys(w for w, _ in hits))
        names = ", ".join(by_primary[p]["displayName"] for _, p in hits)
        ws.append([r["cat"], r["sub"], r["kw"], r["id"], nos, words, names])
        if hits:
            paint(ws, 6, hits[0][0])

    # ---------- sheet 2: Final merged (your structure + Overture)
    ws2 = wb.create_sheet("2 Final merged")
    header(ws2, ["Business Category", "Business Subcategory", "Keywords", "Final ID", "From", "Overture Row No.",
                 "Why it is here"], [40, 42, 60, 9, 22, 16, 60])
    news = defaultdict(list)
    for r in new_rows:
        r["ovno"] = ovno[by_primary[r["match"][0]]["taxonomy"]]
        news[r["cat"]].append(r)
    for cat in list(cat_id) + list(new_cats):
        if cat in new_cats:
            ws2.append([]); title(ws2, f"{cat}   (NEW category from Overture)", 3, "BBDEFB")
        else:
            ws2.append([]); title(ws2, cat, 3)
        for r in (x for x in base if x["cat"] == cat):
            # your row (keyword as in your file); a Same match is noted on it
            same = r["match"]
            ws2.append([cat, r["sub"], r["kw"], r["id"], "Google + Overture" if same else "Google",
                        ", ".join(ovno[by_primary[p]["taxonomy"]] for p in same),
                        "; ".join(f"Overture “{by_primary[p]['displayName']}” is the same" for p in same)])
            if same:
                paint(ws2, 5, "Same")
            # each Similar Overture name: its own row right under it, same subcategory, keyword = the Overture name
            have = {key(x) for x in r["kw"].split(",")}
            for p in r["intent"]:
                name = by_primary[p]["displayName"]
                if key(name) in have:
                    continue
                have.add(key(name))
                ws2.append([cat, r["sub"], name, r["id"], "Similar from Overture", ovno[by_primary[p]["taxonomy"]],
                            f"new keyword: Overture “{name}” means the same as “{r['sub']}”"])
                paint(ws2, 5, "Similar")
        for r in sorted(news.get(cat, []), key=lambda x: x["sub"].lower()):
            ws2.append([cat, r["sub"], r["kw"], r["ovno"], "New from Overture", r["ovno"], r["via"]])
            paint(ws2, 5, "New")

    # ---------- sheet 3: Overture, original format and order; only columns added on the right
    ws3 = wb.create_sheet("3 Overture")
    header(ws3, ["Business Category", "Business Subcategory", "Keywords", "Row No.", "Overture ID", "Result",
                 "Google Row No.", "Google subcategory / where it goes"], [40, 42, 42, 9, 36, 9, 15, 60])
    last = None
    for t in tax_sorted:
        p = t["taxonomy"].split(" > ")
        grp = disp[" > ".join(p[:2])] if len(p) > 1 else f"{disp[p[0]]} (general)"
        if grp != last:
            ws3.append([]); title(ws3, grp, 3); last = grp
        g = result[t["taxonomy"]]; r = g["row"]; word = WORD[g["how"]]
        if word == "New":
            gno, where = "", ("→ your “" if r["cat"] in cat_id else "→ NEW category “") + r["cat"] + "”"
        else:
            gno, where = r["id"], r["sub"]
        ws3.append([grp, t["displayName"], t["displayName"], ovno[t["taxonomy"]], t["primary"], word, gno, where])
        paint(ws3, 6, word)

    out = os.path.join(CAT_DIR, "category_list_final.xlsx")      # never overwritten: _2, _3 ... if it exists
    n = 2
    while os.path.exists(out):
        out = os.path.join(CAT_DIR, f"category_list_final_{n}.xlsx"); n += 1
    wb.save(out)
    cnt = defaultdict(int)
    for g in result.values():
        cnt[WORD[g["how"]]] += 1
    print("file:", out)
    print(f"Google (yours): {len(cat_id)} business categories, {len(base)} rows")
    print("Overture:", len(tax), dict(cnt))
    print(f"final: {len(cat_id) + len(new_cats)} business categories ({len(new_cats)} new), {len(base) + len(new_rows)} rows")
    print("Google rows with Same:", sum(1 for r in base if r['match']), "| with Similar:", sum(1 for r in base if r['intent']))


if __name__ == "__main__":
    sys.exit(main())
