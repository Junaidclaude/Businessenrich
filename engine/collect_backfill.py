"""
collect_backfill.py - PLAN_COLLECT: which keyword x location pairs are REALLY done?   DRY RUN ONLY (writes nothing).

    python engine/collect_backfill.py            # counts + samples on screen, full list in data/reports/

Evidence used (from the database; nothing guessed):
  T  tasks row with status 'done'                       (the existing single source of truth for Google)
  J  engine Google job: job_locations.google_status = 'done' for a job with that keyword
  B  business_keywords (match_via 'google_search') pointing to a task of that keyword x location
  F  a Google business whose first_task_id is a task of that keyword x location
  covered = tasks status 'covered' (a nearby 'done' search reached it) - kept SEPARATE, never counted as done
Files: progress.txt (old scraper) and business_urls*.xlsx are read only if they exist on this PC; their pairs are
listed, never turned into 'done' by this script.

Result classes per pair:
  confirmed      T and at least one of J / B / F
  task_only      T alone (e.g. a search that found 0 new businesses, or a task created by keywords_backfill.py
                 from business_urls.xlsx, where the keyword was ASSUMED to be 'mental health')
  evidence_only  J / B / F but NO done task  -> candidate to mark done (only with your OK, in a later step)
  covered / waiting / collecting / failed     as the tasks table says
Key only from engine/.env (never printed). Output: data/reports/collect_backfill_dryrun_<date>.txt (git-ignored).
"""

import glob
import os
from collections import Counter, defaultdict
from datetime import datetime

import common as C
import overture_area as OA


def main():
    C.utf8_console()
    db = C.connect()
    say = C.say
    say("MODE: DRY RUN (read-only, writes nothing to Supabase)")
    g = lambda path, params, what: OA.get_all(db, path, params, what)

    kw = {k["id"]: k for k in g("/keywords", {"select": "id,text,kind,is_active", "order": "id"}, "keywords")}
    locs = {l["id"]: l for l in g("/locations", {"select": "id,country,state,city,postcode,coord_flag", "order": "id"},
                                  "locations")}
    tasks = g("/tasks", {"select": "id,keyword_id,location_id,status,listings,finished_at,covered_by_id,collector_id",
                         "order": "id"}, "tasks")
    by_task = {t["id"]: t for t in tasks}
    jobs = {j["id"]: j for j in g("/jobs", {"select": "id,type,keyword_id,status", "order": "id"}, "jobs")}
    jl = g("/job_locations", {"select": "job_id,location_id,google_status", "order": "job_id,location_id"}, "job_locations")
    bk = g("/business_keywords", {"select": "business_id,keyword_id,task_id,match_via",
                                  "match_via": "eq.google_search", "order": "business_id,keyword_id"}, "business_keywords")
    fb = g("/businesses", {"select": "id,first_task_id,source", "first_task_id": "not.is.null", "order": "id"},
           "businesses with first_task_id")
    say(f"read: keywords {len(kw):,}, locations {len(locs):,}, tasks {len(tasks):,}, jobs {len(jobs)}, "
        f"job_locations {len(jl)}, business_keywords(google_search) {len(bk):,}, businesses with first_task_id {len(fb):,}")

    ev = defaultdict(set)              # (keyword, location) -> {"T","J","B","F"}
    status = {}
    for t in tasks:
        status[(t["keyword_id"], t["location_id"])] = t["status"]
        if t["status"] == "done":
            ev[(t["keyword_id"], t["location_id"])].add("T")
    for r in jl:
        j = jobs.get(r["job_id"])
        if j and j["keyword_id"] and r["google_status"] == "done":
            ev[(j["keyword_id"], r["location_id"])].add("J")
    bk_no_task, bk_cnt = 0, Counter()
    for r in bk:
        t = by_task.get(r["task_id"]) if r["task_id"] else None
        if not t:
            bk_no_task += 1
            continue
        if t["keyword_id"] != r["keyword_id"]:
            continue                    # link points at a task of ANOTHER keyword: not evidence for this pair
        ev[(t["keyword_id"], t["location_id"])].add("B")
        bk_cnt[(t["keyword_id"], t["location_id"])] += 1
    for b in fb:
        t = by_task.get(b["first_task_id"])
        if t:
            ev[(t["keyword_id"], t["location_id"])].add("F")

    pairs = set(ev) | set(status)
    cls = {}
    for p in pairs:
        e, s = ev.get(p, set()), status.get(p)
        if "T" in e:
            cls[p] = "confirmed" if e - {"T"} else "task_only"
        elif e:
            cls[p] = "evidence_only"
        else:
            cls[p] = s or "?"
    n = Counter(cls.values())
    say("")
    say("RESULT per keyword x location pair:")
    for k in ("confirmed", "task_only", "evidence_only", "covered", "waiting", "collecting", "failed"):
        say(f"   {k:14} {n.get(k, 0):>7,}")
    say(f"   business_keywords google_search rows WITHOUT a task_id (not usable as evidence): {bk_no_task:,}")
    per_kw = Counter((p[0], c) for p, c in cls.items())
    say("")
    say("per keyword:")
    for kid in sorted({p[0] for p in pairs}):
        say(f"   #{kid} '{kw.get(kid, {}).get('text', '?')}': " +
            ", ".join(f"{c} {per_kw[(kid, c)]:,}" for c in ("confirmed", "task_only", "evidence_only", "covered",
                                                             "waiting", "collecting", "failed") if per_kw[(kid, c)]))
    st = Counter((locs[p[1]]["state"] if p[1] in locs else "?", c) for p, c in cls.items())
    say("per state (confirmed + task_only = done; covered separate):")
    for s in sorted({x[0] for x in st}):
        say(f"   {s:6} done {st[(s, 'confirmed')] + st[(s, 'task_only')]:>5,}  (confirmed {st[(s, 'confirmed')]:,})"
            f"  covered {st[(s, 'covered')]:>5,}  evidence_only {st[(s, 'evidence_only')]:,}")
    flagged = [p for p, c in cls.items() if c in ("confirmed", "task_only") and p[1] in locs and locs[p[1]]["coord_flag"]]
    say(f"done pairs at FLAGGED locations (coord_flag set): {len(flagged)}")
    eng = [p for p, e in ev.items() if "J" in e]
    say(f"pairs searched by an ENGINE Google job (J): {len(eng)}; the other done tasks of keyword 2 were written by "
        f"keywords_backfill.py (Phase C + business_urls.xlsx, keyword ASSUMED 'mental health')")

    say("")
    say("files on this PC:")
    for pat in ("progress*.txt", "**/progress*.txt", "business_urls*.xlsx", "data/imports/business_urls_copy_*.xlsx"):
        hits = [h for h in glob.glob(os.path.join(C.ROOT, pat), recursive=True) if ".venv" not in h]
        say(f"   {pat:42} {len(hits)} file(s)" + (f": {[os.path.relpath(h, C.ROOT) for h in hits][:3]}" if hits else ""))
    say("   (progress.txt of maps_scraper_full.py lives at D:\\scrping\\progress.txt on the OLD computer; "
        "it remembers finished ROWS, not keyword x location pairs)")

    os.makedirs(C.REPORTS, exist_ok=True)
    out = C.free_name(os.path.join(C.REPORTS, f"collect_backfill_dryrun_{datetime.now():%Y%m%d}.txt"))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("keyword_id\tkeyword\tlocation_id\tcountry\tstate\tpostcode\tcity\tcoord_flag\ttask_status\tclass\t"
                 "evidence\tgoogle_businesses_linked\n")
        for p in sorted(pairs):
            l = locs.get(p[1], {})
            fh.write(f"{p[0]}\t{kw.get(p[0], {}).get('text', '')}\t{p[1]}\t{l.get('country', '')}\t{l.get('state', '')}\t"
                     f"{l.get('postcode', '')}\t{l.get('city', '')}\t{l.get('coord_flag', '')}\t{status.get(p, '')}\t"
                     f"{cls[p]}\t{''.join(sorted(ev.get(p, set())))}\t{bk_cnt.get(p, 0)}\n")
    say(f"\nfull list ({len(pairs):,} pairs): {os.path.relpath(out, C.ROOT)}")
    say("Nothing was written to Supabase.")


if __name__ == "__main__":
    main()
