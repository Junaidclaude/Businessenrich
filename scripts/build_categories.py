"""
build_categories.py - builds the FINAL category list = Google categories (google_base) + Overture categories
that do not match them (overture_added). Re-runnable; IDs are stable.

    python build_categories.py

Inputs (read-only):
    google-business-profile-categories.csv                 columns: Primary, Subcategory, Specific
    overture_taxonomy/2026-09-23.0_taxonomy.csv            official Overture taxonomy (OvertureMaps/docs repo)
    overture_taxonomy/2026-09-23.0_taxonomy_to_legacy_categories.csv   (legacy names -> taxonomy primary)
    category_overrides.csv   YOUR decisions - they always win (template is created if missing):
        overture_primary,map_to,final_id,is_business_like,note
        - overture_primary + map_to : map_to = a final ID (G0123 / O0045) or the word "added"
        - final_id + is_business_like : true/false, overrides the flag of that final category
    places_canberra.parquet  (optional, only for a coverage check in Stats)

State (kept between runs so IDs never change):
    category_ids.csv         key -> ID registry; backed up into _archive/ before new IDs are appended

Outputs (never overwritten: if a name exists, _2, _3 ... is used):
    category_mapping.csv, final_categories_clean.xlsx

Matching rules (decided_by = claude unless an override exists):
    names are normalised (lowercase, & -> and, UK -> US spelling, light word stemming, filler words such as
    service / company / business removed; store/shop kept as "store").
    high   : same normalised name or same word stems
    medium : fuzzy score >= 0.85, or best match is a broad Google group (Subcategory / Primary), or a tie
    low    : fuzzy score 0.75-0.85 -> NOT applied: the category is added, the candidate is shown in "Check these"
    Depth = Overture level + 1 (Overture "level" is 0-based: level 0 = depth 1).
    Overture categories deeper than depth 3 (depth 4-6) point to the final category of their depth-3 ancestor.
"""

import csv
import difflib
import os
import re
import shutil
import sys
import time
from collections import Counter, defaultdict

# roll-up: categories deeper than this depth (1-based) use the final category of their depth-3 ancestor
ROLLUP_DEPTH = 3
# True = a deep category with a high-confidence direct Google match keeps that match instead of rolling up
KEEP_DIRECT_DEEP_MATCHES = True


def is_deep(o):
    return o["level"] + 1 > ROLLUP_DEPTH

# Project folder = the folder above scripts/. Paths below are relative to it, so the script works
# from wherever it is started (folder layout: docs/MOVES.md).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAT_DIR = os.path.join(ROOT, "data", "categories")
TAX_DIR = os.path.join(ROOT, "data", "overture", "overture_taxonomy")
GOOGLE_CSV = os.path.join(CAT_DIR, "google-business-profile-categories.csv")
TAXONOMY_CSV = os.path.join(TAX_DIR, "2026-09-23.0_taxonomy.csv")
LEGACY_CSV = os.path.join(TAX_DIR, "2026-09-23.0_taxonomy_to_legacy_categories.csv")
OVERRIDES_CSV = os.path.join(CAT_DIR, "category_overrides.csv")
IDS_CSV = os.path.join(CAT_DIR, "category_ids.csv")
PARQUET = os.path.join(ROOT, "data", "overture", "places_canberra.parquet").replace("\\", "/")
MAPPING_OUT = os.path.join(CAT_DIR, "category_mapping.csv")
XLSX_OUT = os.path.join(CAT_DIR, "final_categories_clean.xlsx")
ARCHIVE = os.path.join(ROOT, "_archive")

MEDIUM_MIN = 0.85
LOW_MIN = 0.75

# ---------------------------------------------------------------- business-like flags
# Overture: the category itself or any ancestor in this set => not business-like
OVERTURE_NON_BIZ = {
    "geographic_entities", "park", "recreational_trail_or_path", "sport_court", "sport_field", "stadium_arena",
    "government_office", "military_site", "public_safety_service", "public_facility", "memorial_site",
    "place_of_worship", "religious_landmark", "school", "college_university", "library",
    "public_transit_facility_or_service", "train_station", "rest_stop", "toll_station", "parking", "atm",
    "post_office", "university_housing", "school_district_office", "cemetery",
}
OVERTURE_NON_BIZ_ROOT_ONLY = {"community_and_government"}      # only the level-0 row itself
OVERTURE_BIZ_EXCEPTIONS = {"water_park", "bus_ticket_agency"}  # commercial, although under a list above
# Google: these exact category names are not business-like
GOOGLE_NON_BIZ = {
    "bicycle rack", "free parking lot", "park & ride", "parking garage", "parking lot", "parking lot for bicycles",
    "parking lot for motorcycles", "public parking lot", "public parking space", "tsukigime parking lot",
    "rest stop", "toll road rest stop", "airport", "domestic airport", "international airport",
    "regional airport", "airstrip", "heliport", "post office", "auto rickshaw stand", "cycle rickshaw stand",
    "terminal point", "train yard",
}
PLACEHOLDER = "category not available in this country"

MH_WORDS = ["psycholog", "psychiatr", "psychotherap", "counsel", "mental", "behavioral", "behavioural",
            "addiction", "alcohol_and_drug", "alcohol and drug", "hypnotherap", "sex_therap", "sex therap",
            "eating_disorder", "eating disorder", "marriage", "relationship"]
MH_NOT = ["credit", "career", "college", "student", "debt", "legal", "financial", "school"]
KITCHEN_WORDS = ["kitchen", "cabinet", "remodel", "renovat", "joinery", "countertop", "bathroom", "carpent",
                 "tiling", "tile contractor", "flooring contractor", "flooring_contractor"]

# ---------------------------------------------------------------- name normalisation
SPELL = {"counselling": "counseling", "counsellor": "counselor", "counsellors": "counselors", "centre": "center",
         "centres": "centers", "jewellery": "jewelry", "colour": "color", "organisation": "organization",
         "theatre": "theater", "tyre": "tire", "tyres": "tires", "aluminium": "aluminum", "licence": "license",
         "programme": "program", "catalogue": "catalog", "practise": "practice", "behavioural": "behavioral",
         "storey": "story", "grey": "gray", "mould": "mold", "cosy": "cozy", "favour": "favor"}
FILLER = {"and", "of", "the", "a", "an", "for", "or", "in", "on", "to", "with", "service", "services", "company",
          "companies", "business", "businesses", "provider", "providers", "establishment", "facility", "b2b"}
# words that must NOT be stemmed (stemming would give a different meaning: parking -> park)
STEM_KEEP = {"parking", "building", "buildings", "housing", "clothing", "wedding", "bedding", "lodging",
             "dining", "boxing", "landing", "spring", "ceiling", "printing", "framing", "fencing", "roofing",
             "plumbing", "flooring", "siding", "sporting"}
STEM_KEEP_MAP = {"buildings": "building", "plumbing": "plumb", "flooring": "floor", "roofing": "roof",
                 "printing": "print", "framing": "frame", "fencing": "fence", "siding": "side"}
STORE = {"store", "stores", "shop", "shops", "boutique"}
SUFFIXES = [("ies", "y"), ("ists", ""), ("ist", ""), ("ians", ""), ("ian", ""), ("ings", ""), ("ing", ""),
            ("ers", ""), ("er", ""), ("ors", ""), ("or", ""), ("ry", ""), ("al", ""), ("es", ""), ("s", ""),
            ("y", ""), ("e", "")]


def stem(tok):
    if tok in STEM_KEEP:
        return STEM_KEEP_MAP.get(tok, tok)
    for _ in range(3):  # a few passes: "bakery" -> "bake" -> "bak", "baker" -> "bak"
        for suf, rep in SUFFIXES:
            if tok.endswith(suf) and len(tok) - len(suf) >= 3:
                tok = tok[: len(tok) - len(suf)] + rep
                break
        else:
            break
    return tok


def norm_name(s):
    s = (s or "").lower().replace("&", " and ").replace("_", " ")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(SPELL.get(t, t) for t in s.split())


def stems(s):
    out = []
    for t in norm_name(s).split():
        if t in FILLER:
            continue
        t = "store" if t in STORE else stem(t)
        if t and t not in out:
            out.append(t)
    return out


def similarity(a, b):
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    jac = len(sa & sb) / len(sa | sb)
    ratio = difflib.SequenceMatcher(None, " ".join(sorted(sa)), " ".join(sorted(sb))).ratio()
    return 0.5 * jac + 0.5 * ratio


# ---------------------------------------------------------------- helpers
def next_free(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base}_{n}{ext}"):
        n += 1
    return f"{base}_{n}{ext}"


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


class IdRegistry:
    def __init__(self, path):
        self.path, self.ids, self.new = path, {}, []
        if os.path.exists(path):
            for r in read_csv(path):
                self.ids[r["key"]] = r["id"]

    def get(self, key, prefix):
        if key not in self.ids:
            used = [int(v[1:]) for v in self.ids.values() if v.startswith(prefix)]
            self.ids[key] = f"{prefix}{(max(used) + 1 if used else 1):04d}"
            self.new.append((key, self.ids[key]))
        return self.ids[key]

    def save(self):
        if not self.new:
            return None
        backup = None
        if os.path.exists(self.path):
            os.makedirs(ARCHIVE, exist_ok=True)
            backup = os.path.join(ARCHIVE, f"category_ids.backup_{time.strftime('%Y%m%d_%H%M%S')}.csv")
            shutil.copy2(self.path, backup)
            with open(self.path, "a", encoding="utf-8", newline="") as fh:  # append only: IDs never change
                csv.writer(fh).writerows(self.new)
        else:
            with open(self.path, "w", encoding="utf-8", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["key", "id"])
                w.writerows(self.new)
        return backup


# ---------------------------------------------------------------- main build
def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for p in (GOOGLE_CSV, TAXONOMY_CSV):
        if not os.path.exists(p):
            print(f"STOP: input file missing: {p}")
            sys.exit(2)
    reg = IdRegistry(IDS_CSV)

    # ---- Google rows -> final categories
    g_rows = read_csv(GOOGLE_CSV)
    for need in ("Primary", "Subcategory", "Specific"):
        if need not in g_rows[0]:
            print(f"STOP: column '{need}' not found in {GOOGLE_CSV}: {list(g_rows[0])}")
            sys.exit(2)
    finals = {}          # id -> dict
    google_order = []
    seen_spec = {}
    sub_names = {norm_name(r["Subcategory"]) for r in g_rows if r["Subcategory"].strip()}
    key_count = Counter()
    for r in g_rows:
        P, S, X = r["Primary"].strip(), r["Subcategory"].strip(), r["Specific"].strip()
        level = "specific" if X else ("subcategory" if S else "primary")
        name = X or S or P
        key = f"google|{P}|{S}|{X}"
        key_count[key] += 1
        if key_count[key] > 1:          # identical row repeated in the file: each row still gets its own ID
            key += f"|#{key_count[key]}"
        gid = reg.get(key, "G")
        f = {"final_id": gid, "name": name, "origin": "google_base", "google_level": level,
             "google_primary": P, "google_subcategory": S, "duplicate_of": "", "flag_note": "",
             "is_business_like": True, "biz_reason": "", "mapped_overture": [], "decided_by": "claude"}
        key = norm_name(name)
        if name.lower() == PLACEHOLDER:
            f["flag_note"] = "placeholder row in the Google list - not a real category"
            f["is_business_like"] = False
            f["biz_reason"] = "placeholder"
        if level == "specific":
            if key in seen_spec:
                f["duplicate_of"] = seen_spec[key]
                f["flag_note"] = (f["flag_note"] + "; " if f["flag_note"] else "") + \
                    f"same name already listed as {seen_spec[key]}"
            else:
                seen_spec[key] = gid
            if key in sub_names:
                f["flag_note"] = (f["flag_note"] + "; " if f["flag_note"] else "") + "same name as a Google group header"
        if name.lower() in GOOGLE_NON_BIZ:
            f["is_business_like"] = False
            f["biz_reason"] = "listed as non-business (transit / parking / airport / post office)"
        finals[gid] = f
        google_order.append(gid)

    # matching targets: canonical, non-placeholder Google rows
    targets = []
    for gid in google_order:
        f = finals[gid]
        if f["duplicate_of"] or f["name"].lower() == PLACEHOLDER:
            continue
        targets.append({"id": gid, "norm": norm_name(f["name"]), "stems": stems(f["name"]),
                        "level": f["google_level"]})
    by_stem = defaultdict(list)
    for t in targets:
        for s in t["stems"]:
            by_stem[s].append(t)
    level_rank = {"specific": 0, "subcategory": 1, "primary": 2}

    # ---- Overture taxonomy
    tax = read_csv(TAXONOMY_CSV)
    legacy = defaultdict(list)
    if os.path.exists(LEGACY_CSV):
        for r in read_csv(LEGACY_CSV):
            if r["legacy_primary_category"] != r["taxonomy_primary"]:
                legacy[r["taxonomy_primary"]].append(r["legacy_primary_category"])
    ov = {}
    for r in tax:
        path = [p.strip() for p in r["taxonomy"].split(">")]
        lvl = int(r["level"])
        prim = r["primary"]
        if prim in OVERTURE_BIZ_EXCEPTIONS:
            biz, why = True, "commercial exception"
        elif any(p in OVERTURE_NON_BIZ for p in path):
            biz, why = False, "in non-business group: " + next(p for p in path if p in OVERTURE_NON_BIZ)
        elif prim in OVERTURE_NON_BIZ_ROOT_ONLY:
            biz, why = False, "government / community top-level group"
        else:
            biz, why = True, ""
        ov[prim] = {"primary": prim, "display": r["displayName"], "level": lvl, "path": path,
                    "hierarchy": r["taxonomy"], "basic": r.get("basicCategory", ""), "is_business_like": biz,
                    "biz_reason": why, "legacy": legacy.get(prim, [])}

    def best_match(o):
        on, os_ = norm_name(o["display"]), stems(o["display"])
        cands = {}
        for s in os_:
            for t in by_stem.get(s, []):
                cands[t["id"]] = t
        scored = []
        for t in cands.values():
            if t["norm"] == on:
                typ, sc = "exact_name", 1.0
            elif os_ and set(t["stems"]) == set(os_):
                typ, sc = "same_stems", 0.99
            else:
                typ, sc = "fuzzy", similarity(os_, t["stems"])
            scored.append((sc, -level_rank[t["level"]] * 0.001, typ, t))
        if not scored:
            return None
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        top = scored[0]
        ties = [s for s in scored[1:] if abs(s[0] - top[0]) < 1e-9 and s[3]["level"] == top[3]["level"]]
        return {"score": top[0], "type": top[2], "target": top[3], "ties": [s[3] for s in ties]}

    # ---- automatic decisions (all depths; deep ones are replaced by the roll-up later)
    decisions = {}
    for prim, o in ov.items():
        m = best_match(o)
        d = {"match_type": "", "google_id": "", "google_name": "", "final_id": "", "confidence": "",
             "reason": "", "decided_by": "claude", "suggestion": "", "own_best": ""}
        if m:
            d["own_best"] = f"{m['target']['id']} {finals[m['target']['id']]['name']} ({m['score']:.2f})"
        apply_it = False
        if m and m["score"] >= MEDIUM_MIN:
            t = m["target"]
            conf = "high" if m["type"] in ("exact_name", "same_stems") else "medium"
            reason = {"exact_name": "same name", "same_stems": "same words after normalising",
                      "fuzzy": f"close name (score {m['score']:.2f})"}[m["type"]]
            if t["level"] != "specific":
                conf = "medium"
                reason += f"; matched a broad Google {t['level']}"
            if m["ties"]:
                conf = "medium"
                reason += "; tie with " + ", ".join(f"{x['id']} {finals[x['id']]['name']}" for x in m["ties"][:3])
            d.update(match_type=m["type"], google_id=t["id"], google_name=finals[t["id"]]["name"],
                     final_id=t["id"], confidence=conf, reason=reason)
            apply_it = True
        if not apply_it:
            d["match_type"] = "added"
            if m and m["score"] >= LOW_MIN:
                d["confidence"] = "low"
                d["suggestion"] = f"{m['target']['id']} {finals[m['target']['id']]['name']}"
                d["reason"] = (f"weak candidate '{finals[m['target']['id']]['name']}' (score {m['score']:.2f}) "
                               f"not applied - added as new category")
            else:
                d["confidence"] = "high"
                d["reason"] = "no similar Google category" + (" (only distant candidates)" if m else "")
        decisions[prim] = d

    # ---- your overrides (depth 1-3 first, deep ones after inheritance)
    if not os.path.exists(OVERRIDES_CSV):
        with open(OVERRIDES_CSV, "w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh).writerow(["overture_primary", "map_to", "final_id", "is_business_like", "note"])
        print(f"created empty template: {OVERRIDES_CSV}")
    overrides = read_csv(OVERRIDES_CSV)
    o_map = {r["overture_primary"].strip(): r for r in overrides
             if r.get("overture_primary", "").strip() and r.get("map_to", "").strip()}
    o_flag = {r["final_id"].strip(): r for r in overrides
              if r.get("final_id", "").strip() and r.get("is_business_like", "").strip()}
    override_problems = []

    def apply_override(prim):
        r = o_map[prim]
        target = r["map_to"].strip()
        d = decisions[prim]
        if target.lower() == "added":
            d.update(match_type="added", google_id="", google_name="", final_id="", confidence="user",
                     reason=r.get("note", "") or "your override: added", decided_by="user")
        elif target in finals or target in reg.ids.values():
            d.update(match_type="override", final_id=target, confidence="user",
                     google_id=target if target.startswith("G") else "",
                     google_name=finals[target]["name"] if target in finals else "",
                     reason=r.get("note", "") or f"your override -> {target}", decided_by="user")
        else:
            override_problems.append(f"{prim}: map_to '{target}' is not a known ID - ignored")

    for prim in o_map:
        if prim not in ov:
            override_problems.append(f"{prim}: not an Overture category - ignored")
        elif not is_deep(ov[prim]):
            apply_override(prim)

    # ---- overture_added final categories (depth 1-3 without a Google match)
    for prim, o in ov.items():
        d = decisions[prim]
        if not is_deep(o) and d["match_type"] == "added":
            oid = reg.get(f"overture|{prim}", "O")
            d["final_id"] = oid
            finals[oid] = {"final_id": oid, "name": o["display"], "origin": "overture_added",
                           "google_level": "", "google_primary": "", "google_subcategory": "",
                           "duplicate_of": "", "flag_note": "", "is_business_like": o["is_business_like"],
                           "biz_reason": o["biz_reason"], "mapped_overture": [], "decided_by": d["decided_by"],
                           "overture_hierarchy": o["hierarchy"]}
    # overrides that point to an O-id that was not created in this run (e.g. map_to another added category)
    for prim, d in decisions.items():
        if d["final_id"] and d["final_id"] not in finals and d["final_id"].startswith("O"):
            override_problems.append(f"{prim}: target {d['final_id']} is not an active final category")

    # ---- deep categories (depth 4-6) inherit from their depth-3 ancestor
    for prim, o in ov.items():
        if is_deep(o):
            d = decisions[prim]
            if KEEP_DIRECT_DEEP_MATCHES and d["confidence"] == "high" and d["final_id"].startswith("G"):
                d["reason"] += f"; deeper than depth {ROLLUP_DEPTH} but kept its direct Google match"
            else:
                anc = o["path"][ROLLUP_DEPTH - 1]
                a = decisions[anc]
                d.update(match_type="via_depth3_ancestor", google_id=a["google_id"],
                         google_name=a["google_name"], final_id=a["final_id"],
                         confidence=a["confidence"], decided_by=a["decided_by"], suggestion="",
                         reason=f"depth {o['level'] + 1} (deeper than {ROLLUP_DEPTH}) -> uses depth-3 ancestor '{anc}'")
            if prim in o_map:
                apply_override(prim)

    # ---- link Overture categories to finals; flags
    for prim, d in decisions.items():
        if d["final_id"] in finals:
            finals[d["final_id"]]["mapped_overture"].append(prim)
    for gid, f in finals.items():
        if f["origin"] == "google_base" and f["is_business_like"]:
            bad = [p for p in f["mapped_overture"] if not ov[p]["is_business_like"]
                   and decisions[p]["confidence"] in ("high", "medium", "user")
                   and decisions[p]["match_type"] != "via_depth3_ancestor"]
            if bad:
                f["is_business_like"] = False
                f["biz_reason"] = "matched non-business Overture categories: " + ", ".join(bad[:3])
    for fid, r in o_flag.items():
        if fid in finals:
            finals[fid]["is_business_like"] = r["is_business_like"].strip().lower() in ("true", "1", "yes", "y")
            finals[fid]["biz_reason"] = r.get("note", "") or "your override"
            finals[fid]["decided_by"] = "user"
        else:
            override_problems.append(f"final_id {fid}: unknown - is_business_like override ignored")

    backup = reg.save()

    # ---------------------------------------------------------------- outputs
    def gpath(f):
        return " > ".join(x for x in (f["google_primary"], f["google_subcategory"],
                                       f["name"] if f["google_level"] == "specific" else "") if x)

    map_rows = []
    for gid in google_order:
        f = finals[gid]
        tgt = finals[f["duplicate_of"]] if f["duplicate_of"] else f
        map_rows.append({
            "source": "google", "source_id": gid, "source_category": f["name"], "source_display_name": f["name"],
            "source_level": f["google_level"], "source_path": gpath(f), "legacy_overture_names": "",
            "final_id": tgt["final_id"], "final_name": tgt["name"], "final_origin": tgt["origin"],
            "final_is_business_like": tgt["is_business_like"], "source_is_business_like": f["is_business_like"],
            "match_type": "duplicate" if f["duplicate_of"] else "google_base", "matched_google_id": "",
            "matched_google_name": "", "confidence": "high",
            "reason": f["flag_note"] or "your Google category", "decided_by": "claude"})
    for prim, o in ov.items():
        d = decisions[prim]
        f = finals.get(d["final_id"], {})
        map_rows.append({
            "source": "overture", "source_id": "", "source_category": prim, "source_display_name": o["display"],
            "source_level": o["level"], "source_path": o["hierarchy"], "legacy_overture_names": "; ".join(o["legacy"]),
            "final_id": d["final_id"], "final_name": f.get("name", ""), "final_origin": f.get("origin", ""),
            "final_is_business_like": f.get("is_business_like", ""), "source_is_business_like": o["is_business_like"],
            "match_type": d["match_type"], "matched_google_id": d["google_id"], "matched_google_name": d["google_name"],
            "confidence": d["confidence"], "reason": d["reason"], "decided_by": d["decided_by"]})
    mapping_path = next_free(MAPPING_OUT)
    with open(mapping_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(map_rows[0]))
        w.writeheader()
        w.writerows(map_rows)

    # ---- stats
    ov_d = [decisions[p] for p in ov]
    shallow = [p for p in ov if not is_deep(ov[p])]
    deep = [p for p in ov if is_deep(ov[p])]
    to_google = [p for p in shallow if decisions[p]["final_id"].startswith("G")]
    added = [p for p in shallow if decisions[p]["final_id"].startswith("O")]
    n_google = len(google_order)
    n_added = sum(1 for f in finals.values() if f["origin"] == "overture_added")
    stats = [
        ("Google rows (all are final categories, origin google_base)", n_google),
        ("  of which specific categories", sum(1 for g in google_order if finals[g]["google_level"] == "specific")),
        ("  of which group headers (subcategory / primary)",
         sum(1 for g in google_order if finals[g]["google_level"] != "specific")),
        ("  flagged duplicates (duplicate_of set)", sum(1 for g in google_order if finals[g]["duplicate_of"])),
        ("  placeholder rows ('Category not available in this country')",
         sum(1 for g in google_order if finals[g]["name"].lower() == PLACEHOLDER)),
        ("Overture categories (official taxonomy 2026-09-23.0)", len(ov)),
        ("  depth 1-3 (Overture level 0-2, decided directly)", len(shallow)),
        ("  depth 4-6 (Overture level 3-5, point to depth-3 ancestor)", len(deep)),
        ("     of which rolled up", sum(1 for p in deep if decisions[p]["match_type"] == "via_depth3_ancestor")),
        ("  depth 1-3 matched to a Google category", len(to_google)),
        ("     high", sum(1 for p in to_google if decisions[p]["confidence"] == "high")),
        ("     medium", sum(1 for p in to_google if decisions[p]["confidence"] == "medium")),
        ("     by your override", sum(1 for p in to_google if decisions[p]["confidence"] == "user")),
        ("  depth 1-3 added as new categories (overture_added)", len(added)),
        ("     with a weak Google candidate (low - check)", sum(1 for p in added if decisions[p]["confidence"] == "low")),
        ("Google categories that received at least one Overture match",
         sum(1 for g in google_order if finals[g]["mapped_overture"])),
        ("FINAL categories total (google_base + overture_added)", n_google + n_added),
        ("  google_base", n_google),
        ("  overture_added", n_added),
        ("  not business-like (flag)", sum(1 for f in finals.values() if not f["is_business_like"])),
        ("Rows in 'Check these' (depth 1-3, medium / low)",
         sum(1 for p in shallow if decisions[p]["confidence"] in ("medium", "low"))),
        ("Overrides applied (mapping / business flag)",
         f"{sum(1 for d in ov_d if d['confidence'] == 'user')} / {sum(1 for fid in o_flag if fid in finals)}"),
        ("New IDs assigned in this run", len(reg.new)),
    ]
    try:
        import duckdb
        cats = [r[0] for r in duckdb.connect().execute(
            f"SELECT DISTINCT taxonomy.\"primary\" FROM read_parquet('{PARQUET}') WHERE taxonomy.\"primary\" IS NOT NULL").fetchall()]
        known = set(ov) | {l for o in ov.values() for l in o["legacy"]}
        stats.append(("Canberra parquet: distinct categories / found in taxonomy",
                      f"{len(cats)} / {sum(1 for c in cats if c in known)}"))
    except Exception as e:  # noqa: BLE001 - optional check only
        stats.append(("Canberra parquet coverage check", f"skipped: {type(e).__name__}: {e}"[:120]))

    # ---- Excel
    try:
        import openpyxl
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("openpyxl not available - Excel skipped (category_mapping.csv was written).")
        openpyxl = None
    xlsx_path = None
    if openpyxl:
        wb = openpyxl.Workbook()
        bold = Font(bold=True)

        def sheet(title, header, rows, first=False):
            ws = wb.active if first else wb.create_sheet(title)
            ws.title = title
            ws.append(header)
            for r in rows:
                ws.append([None if v == "" else v for v in r])
            for c in ws[1]:
                c.font = bold
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = f"A1:{get_column_letter(len(header))}{max(ws.max_row, 1)}"
            for i in range(1, len(header) + 1):
                L = get_column_letter(i)
                longest = max((len(str(c.value)) for c in ws[L] if c.value is not None), default=8)
                ws.column_dimensions[L].width = min(max(longest + 2, 8), 50)

        fin_sorted = [finals[g] for g in google_order] + sorted(
            (f for f in finals.values() if f["origin"] == "overture_added"), key=lambda f: f["final_id"])
        sheet("Final categories",
              ["final_id", "final_name", "origin", "google_level", "google_primary", "google_subcategory",
               "overture_hierarchy (added only)", "is_business_like", "business_flag_reason", "duplicate_of",
               "flag_note", "overture_categories_mapped_count", "overture_categories_mapped", "decided_by"],
              [[f["final_id"], f["name"], f["origin"], f["google_level"], f["google_primary"], f["google_subcategory"],
                f.get("overture_hierarchy", ""), f["is_business_like"], f["biz_reason"], f["duplicate_of"],
                f["flag_note"], len(f["mapped_overture"]), "; ".join(f["mapped_overture"]), f["decided_by"]]
               for f in fin_sorted], first=True)
        o_header = ["overture_primary", "display_name", "level", "hierarchy", "legacy_names",
                    "overture_is_business_like", "matched_google_id", "matched_google_name (or added)",
                    "match_type", "final_id", "final_name", "final_origin", "confidence", "reason",
                    "weak_candidate (not applied)", "own_best_google_candidate", "decided_by"]

        def orow(p):
            o, d = ov[p], decisions[p]
            f = finals.get(d["final_id"], {})
            return [p, o["display"], o["level"], o["hierarchy"], "; ".join(o["legacy"]), o["is_business_like"],
                    d["google_id"], d["google_name"] or ("added" if d["final_id"].startswith("O") else ""),
                    d["match_type"], d["final_id"], f.get("name", ""), f.get("origin", ""), d["confidence"],
                    d["reason"], d["suggestion"], d["own_best"], d["decided_by"]]
        sheet("Overture to final", o_header, [orow(p) for p in ov])
        check = [p for p in ov if decisions[p]["confidence"] in ("medium", "low") and not is_deep(ov[p])]
        check.sort(key=lambda p: (decisions[p]["confidence"] != "low", p))
        sheet("Check these", o_header, [orow(p) for p in check])

        def topic(text):
            t = " " + text.lower().replace("_", " ") + " "
            tags = []
            # whole-word start match, so "environmental" is not "mental"
            if any(re.search(r"\b" + re.escape(w.replace("_", " ")), t) for w in MH_WORDS) \
                    and not any(w in t for w in MH_NOT):
                tags.append("mental health")
            if any(w in t for w in KITCHEN_WORDS):
                tags.append("kitchen / renovation")
            return ", ".join(tags)
        mk = []
        for gid in google_order:
            tg = topic(finals[gid]["name"])
            if tg:
                f = finals[gid]
                mk.append([tg, "google", f["name"], gid, f["name"], f["origin"], "high", f["is_business_like"],
                           len(f["mapped_overture"]), "; ".join(f["mapped_overture"])])
        for p, o in ov.items():
            tg = topic(p + " " + o["display"])
            if tg:
                d = decisions[p]
                f = finals.get(d["final_id"], {})
                mk.append([tg, "overture", p, d["final_id"], f.get("name", ""), f.get("origin", ""),
                           d["confidence"], f.get("is_business_like", ""), "", ""])
        mk.sort(key=lambda r: (r[0], r[1], r[2]))
        sheet("Mental health and kitchen",
              ["topic", "source", "source category", "final_id", "final_name", "final_origin", "confidence",
               "is_business_like", "overture mapped (google rows)", "overture categories mapped"], mk)
        sheet("Stats", ["item", "value"], [list(s) for s in stats] + [
            ["", ""], ["Inputs", f"{GOOGLE_CSV}; {TAXONOMY_CSV}; {OVERRIDES_CSV}"],
            ["Overrides file format", "overture_primary,map_to,final_id,is_business_like,note (yours always win)"],
            ["Problems with overrides", "; ".join(override_problems) or "none"]])
        xlsx_path = next_free(XLSX_OUT)
        try:
            wb.save(xlsx_path)
        except PermissionError as e:
            print(f"STOP: cannot write {xlsx_path} (open in Excel?): {e}")
            sys.exit(3)

    # ---- console report
    print(f"written: {os.path.abspath(mapping_path)}  ({len(map_rows)} rows)")
    if xlsx_path:
        print(f"written: {os.path.abspath(xlsx_path)}")
    print(f"ID registry: {IDS_CSV} (+{len(reg.new)} new IDs)" + (f"; backup: {backup}" if backup else ""))
    if override_problems:
        print("override problems: " + "; ".join(override_problems))
    print("\n=== STATS ===")
    for k, v in stats:
        print(f"{k:<66} {v}")


if __name__ == "__main__":
    main()
