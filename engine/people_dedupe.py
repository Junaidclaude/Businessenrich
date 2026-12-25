"""
P2b: mark the same person found more than once at the SAME company (different spellings / pages).

    python people_dedupe.py            dry run: groups + report CSV, nothing written
    python people_dedupe.py --apply    CSV backup, then set people.duplicate_of on the extra copies

Rules: people_names.same_person (same company only). One row per group stays the main row, picked by:
a row the others already point to stays main; else email > job title > known seniority > medium confidence >
most name words (titles after the name not counted) > shortest written name > oldest id.
Nothing is deleted or merged: the copies are only marked, so the app can list them as "also written as".
Run again any time: rows already marked are re-checked, and a mark is only added, never removed.
"""
import argparse
import csv
import datetime as dt
import os
from collections import defaultdict

import common as C
import people_names as PN
import run_sql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def groups(rows):
    """rows of one company -> list of groups (each a list of rows) with 2+ rows; union of same_person pairs"""
    parent = {r["id"]: r["id"] for r in rows}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if PN.same_person(a["name"], b["name"]):
                parent[find(a["id"])] = find(b["id"])
    out = defaultdict(list)
    for r in rows:
        out[find(r["id"])].append(r)
    return [g for g in out.values() if len(g) > 1]


def main_row(g):
    """the row that stays: a row the others already point to stays main (a mark is never removed, so changing the
    main would hide both); else email > title > seniority > confidence > most name words (titles written after the
    name do not count) > shortest written name ("Dr A B" before "Dr A B Dr") > oldest id"""
    pointed = {r["duplicate_of"] for r in g if r["duplicate_of"]}
    return max(g, key=lambda r: (r["id"] in pointed, not r["duplicate_of"], bool(r["email"]), bool(r["title"]),
                                 r["seniority"] != "unknown", r["confidence"] == "medium",
                                 len(PN.split_name(r["name"])[3]), -len(r["name"]), -r["id"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    db = run_sql.connect()
    cols = ["id", "business_id", "name", "title", "seniority", "email", "confidence", "duplicate_of"]
    rows = [dict(zip(cols, r)) for r in db.execute(
        f"select {', '.join(cols)} from public.people where is_person order by business_id, id").fetchall()]
    by_biz = defaultdict(list)
    for r in rows:
        by_biz[r["business_id"]].append(r)

    marks, report = [], []
    for bid, rs in by_biz.items():
        for g in groups(rs):
            keep = main_row(g)
            for r in sorted(g, key=lambda x: x["id"]):
                is_main = r["id"] == keep["id"]
                report.append({"business_id": bid, "group_main_id": keep["id"], "id": r["id"], "name": r["name"],
                               "title": r["title"], "seniority": r["seniority"], "email": r["email"],
                               "action": "main row" if is_main else f"mark duplicate_of {keep['id']}"})
                if not is_main and r["duplicate_of"] != keep["id"]:
                    marks.append((keep["id"], r["id"], r["duplicate_of"]))
            print(f"company {bid}: keep #{keep['id']} {keep['name']!r} ({keep['title'] or 'no title'})  |  copies: " +
                  ", ".join(f"#{r['id']} {r['name']!r}" for r in g if r["id"] != keep["id"]))

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(os.path.join(ROOT, "data", "reports"), exist_ok=True)
    rep = C.free_name(os.path.join(ROOT, "data", "reports", f"people_dedupe_{ts}.csv"))
    with open(rep, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["business_id", "group_main_id", "id", "name", "title", "seniority", "email", "action"])
        w.writeheader(); w.writerows(report)
    print(f"\npeople checked: {len(rows)}   groups: {len({x['group_main_id'] for x in report})}   rows to mark: {len(marks)}")
    print("report:", rep)
    if not a.apply:
        print("DRY RUN: nothing written. Add --apply to write.")
        return
    if not marks:
        print("nothing to mark")
        return
    os.makedirs(os.path.join(ROOT, "data", "backups"), exist_ok=True)
    bak = C.free_name(os.path.join(ROOT, "data", "backups", f"people_dedupe_before_{ts}.csv"))
    with open(bak, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["id", "duplicate_of_before"])
        for _, pid, old in marks:
            w.writerow([pid, "" if old is None else old])
    print("backup:", bak)
    with db.transaction():
        db.cursor().executemany("update public.people set duplicate_of = %s where id = %s", [(k, pid) for k, pid, _ in marks])
    # people counts per keyword / location use only main rows now: refresh the keywords these companies belong to
    bids = sorted({r["business_id"] for r in report})
    kws = [k for (k,) in db.execute("select distinct keyword_id from public.business_keywords where business_id = any(%s)", (bids,)).fetchall()]
    for k in kws:
        db.execute("select public.engine_refresh_keyword_stats(%s)", (k,))
    print(f"marked {len(marks)} rows; refreshed keyword stats for {len(kws)} keyword(s)")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      people_dedupe.py --apply: marked {len(marks)} duplicate people (no delete), backup {os.path.basename(bak)}\n")


if __name__ == "__main__":
    main()
