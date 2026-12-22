"""
keywords_backfill.py - PLAN_V2 K1: turn what was ALREADY collected into keyword data (no scraping).

    python engine/keywords_backfill.py            # DRY RUN: counts + samples, writes nothing
    python engine/keywords_backfill.py --apply

For keyword "mental health":
  1. tasks 'done' for the 3 Phase C locations (City 2601, Gungahlin 2912, Farrer 2607; listings from the scrape cache)
  2. tasks 'done' for every search location in business_urls.xlsx (search_postcode + search_place + state ->
     location; read from the newest COPY in data/imports/, the original file is not opened)
  3. business_keywords links for the Google businesses of that file (match_via google_search, distance from the
     file, task = its search). Existing links are never changed (insert-or-ignore).
  4. engine_mark_covered(keyword, 5 km) + engine_refresh_keyword_stats(keyword)   (functions from engine_keywords_1.sql)
Only inserts (tasks, business_keywords, keyword_location_stats). Nothing is deleted or overwritten.
"""

import argparse
import datetime as dt
import glob
import json
import os
from collections import Counter, defaultdict

import common as C
import overture_area as OA
import import_google_file as IG

KEYWORD = "mental health"
PHASE_C = [1764, 1897, 1796]
COVER_KM = 5.0


def newest_copy():
    files = sorted(glob.glob(os.path.join(C.ROOT, "data", "imports", "business_urls_copy_*.xlsx")), key=os.path.getmtime)
    if not files:
        C.stop("no copy of business_urls.xlsx in data/imports/ (run engine/import_google_file.py first)")
    return files[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    say = C.say
    say(f"MODE: {'APPLY' if a.apply else 'DRY RUN (writes nothing)'}")
    db = C.connect()
    kw = OA.get_all(db, "/keywords", {"select": "id,text", "text": f"eq.{KEYWORD}", "kind": "eq.KEYWORD"}, "keyword")
    if not kw:
        C.stop(f"keyword '{KEYWORD}' not found")
    kw_id = kw[0]["id"]
    have_tasks = {t["location_id"]: t for t in OA.get_all(db, "/tasks", {"select": "id,location_id,status",
                                                                          "keyword_id": f"eq.{kw_id}", "order": "id"}, "tasks")}
    say(f"keyword '{KEYWORD}' id {kw_id}; tasks already: {len(have_tasks)}")

    # 1. Phase C locations
    stats = {s["location_id"]: s for s in OA.get_all(db, "/location_stats", {
        "select": "location_id,google_done_at", "location_id": "in.(" + ",".join(map(str, PHASE_C)) + ")"}, "stats")}
    tasks = {}
    for lid in PHASE_C:
        cp = os.path.join(C.STATE_DIR, "google_cache", f"loc_{lid}_mental_health.json")
        listings = None
        if os.path.exists(cp):
            with open(cp, encoding="utf-8") as fh:
                listings = json.load(fh).get("listings")
        tasks[lid] = {"keyword_id": kw_id, "location_id": lid, "status": "done", "listings": listings,
                      "cover_km": COVER_KM, "finished_at": (stats.get(lid) or {}).get("google_done_at"),
                      "_from": "Phase C"}

    # 2. searches of business_urls.xlsx
    path = newest_copy()
    hdr, raw, _ = IG.read_xlsx(path)
    ix = {h: i for i, h in enumerate(hdr)}
    for c in ("search_postcode", "search_place", "state", "search_lat", "search_lng", "listing_url", "distance_km"):
        if c not in ix:
            C.stop(f"column '{c}' not in {os.path.basename(path)}; columns: {hdr}")
    locs = OA.get_all(db, "/locations", {"select": "id,state,city,postcode,latitude,longitude,coord_flag",
                                         "country": "eq.AU", "order": "id"}, "AU locations")
    by_key = defaultdict(list)
    for l in locs:
        by_key[(l["state"], l["postcode"])].append(l)
    locator = OA.Locator(locs)
    searches = defaultdict(list)
    for n, r in enumerate(raw, start=2):
        g = lambda c: r[ix[c]] if ix[c] < len(r) else None  # noqa: E731
        pc = str(g("search_postcode") or "").strip()
        pc = pc.split(".")[0].zfill(4) if pc else ""
        searches[(str(g("state") or "").strip().upper(), pc, str(g("search_place") or "").strip())].append(r)
    search_loc, how = {}, Counter()
    for (st, pc, place), rows in searches.items():
        cands = by_key.get((st, pc), [])
        exact = [l for l in cands if l["city"].lower() == place.lower()]
        g0 = rows[0]
        slat, slng = IG.fnum(g0[ix["search_lat"]]), IG.fnum(g0[ix["search_lng"]])
        if exact:
            loc, h = exact[0], "same state + postcode + place"
        elif cands and slat is not None:
            loc = min(cands, key=lambda l: OA.km_fast(slat, slng, l["latitude"], l["longitude"]))
            h = "same state + postcode, nearest"
        else:
            loc, h = (locator.find(slat, slng, pc) if slat is not None else None), "nearest location"
        how[h if loc else "no location"] += 1
        if loc:
            search_loc[(st, pc, place)] = loc
            if loc["id"] not in tasks:
                tasks[loc["id"]] = {"keyword_id": kw_id, "location_id": loc["id"], "status": "done",
                                    "listings": 0, "cover_km": COVER_KM, "finished_at": None,
                                    "_from": "business_urls.xlsx"}
            if tasks[loc["id"]]["_from"] == "business_urls.xlsx":
                tasks[loc["id"]]["listings"] += len(rows)
    mtime = dt.datetime.fromtimestamp(os.path.getmtime(os.path.join(C.ROOT, "business_urls.xlsx")),
                                      dt.timezone.utc).isoformat()
    for t in tasks.values():
        if t["_from"] == "business_urls.xlsx":
            t["finished_at"] = mtime          # the file's last change = when that scrape finished (best we know)
    new_tasks = [t for lid, t in tasks.items() if lid not in have_tasks]
    say(f"searches in the file: {len(searches)} -> location: {dict(how)}")
    say(f"tasks 'done' to add: {len(new_tasks)} (Phase C {sum(1 for t in new_tasks if t['_from'] == 'Phase C')}, "
        f"file {sum(1 for t in new_tasks if t['_from'] != 'Phase C')}); already there: {len(tasks) - len(new_tasks)}")
    for t in new_tasks[:5]:
        l = next((x for x in locs if x["id"] == t["location_id"]), {})
        say(f"    task: location #{t['location_id']} {l.get('city')} {l.get('state')} {l.get('postcode')}  "
            f"listings {t['listings']}  ({t['_from']})")

    # 3. business_keywords for the file's Google businesses
    biz = {b["google_place_key"]: b["id"] for b in OA.get_all(db, "/businesses", {
        "select": "id,google_place_key", "google_place_key": "not.is.null", "merged_into_id": "is.null",
        "order": "id"}, "Google businesses")}
    have_links = {b["business_id"] for b in OA.get_all(db, "/business_keywords", {
        "select": "business_id", "keyword_id": f"eq.{kw_id}", "order": "id"}, "links")}
    links, seen, nobiz = [], set(), 0
    for key_s, rows in searches.items():
        loc = search_loc.get(key_s)
        for r in rows:
            m = IG.KEY_RE.search(str(r[ix["listing_url"]] or ""))
            bid = biz.get(m.group(1).lower()) if m else None
            if not bid:
                nobiz += 1
                continue
            if bid in seen or bid in have_links:
                continue
            seen.add(bid)
            links.append({"business_id": bid, "keyword_id": kw_id, "distance_km": IG.fnum(r[ix["distance_km"]]),
                          "match_via": "google_search", "_loc": loc["id"] if loc else None})
    say(f"business_keywords to add: {len(links)} (already linked {len(have_links)}; file rows without a business "
        f"in the database: {nobiz} = outside Australia / repeats)")

    if not a.apply:
        say("\nDRY RUN finished: nothing written.")
        return

    size0 = C.db_size_mb(db)
    if size0 + 2 > C.SIZE_LIMIT_MB:
        C.stop(f"database {size0} MB: too close to the limit")
    rows = [{k: v for k, v in t.items() if not k.startswith("_")} for t in new_tasks]
    for i in range(0, len(rows), 500):
        db.call("POST", "/tasks", "insert tasks", body=rows[i:i + 500], params={"on_conflict": "keyword_id,location_id"},
                prefer="resolution=ignore-duplicates,return=minimal")
    task_id = {t["location_id"]: t["id"] for t in OA.get_all(db, "/tasks", {"select": "id,location_id",
               "keyword_id": f"eq.{kw_id}", "order": "id"}, "tasks")}
    body = [{"business_id": l["business_id"], "keyword_id": kw_id, "distance_km": l["distance_km"],
             "match_via": "google_search", "task_id": task_id.get(l["_loc"])} for l in links]
    for i in range(0, len(body), 500):
        db.call("POST", "/business_keywords", "insert business_keywords", body=body[i:i + 500],
                params={"on_conflict": "business_id,keyword_id"}, prefer="resolution=ignore-duplicates,return=minimal")
    # Phase C links have no task yet: set it only where empty
    for lid in PHASE_C:
        if lid in task_id:
            pass  # their links were written per business; the task link is optional (left empty)
    cov = db.rpc("engine_mark_covered", "mark covered", {"p_keyword_id": kw_id, "p_km": COVER_KM})
    st = db.rpc("engine_refresh_keyword_stats", "refresh stats", {"p_keyword_id": kw_id})
    say(f"written: tasks done {len(rows)}, business_keywords {len(body)}, covered {cov}, stats rows {st}")
    cnt = Counter(t["status"] for t in OA.get_all(db, "/tasks", {"select": "status", "keyword_id": f"eq.{kw_id}",
                                                                   "order": "id"}, "tasks"))
    say(f"tasks for '{KEYWORD}' now: {dict(cnt)}")
    say(f"database size: before {size0} MB -> after {C.db_size_mb(db)} MB (limit {C.SIZE_LIMIT_MB} MB)")


if __name__ == "__main__":
    main()
