"""
P2 backfill: fill prefix / first_name / last_name / title / seniority / is_person for people rows.

    python people_p2.py            dry run: report in data/reports/people_p2_<time>.csv, nothing written
    python people_p2.py --apply    CSV backup of the rows it changes (data/backups/), then UPDATE only those columns
    python people_p2.py --all      also redo rows filled before (default: only rows never parsed)

Only the new P2 columns are written. name / role / role_text / email are never changed; no row is deleted.
"""
import argparse
import csv
import datetime as dt
import os

import common as C
import people_names as PN
import run_sql

COLS = ["prefix", "first_name", "last_name", "title", "seniority", "is_person", "not_person_reason"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    db = run_sql.connect()
    where = "" if a.all else "where name_parsed_at is null"
    rows = db.execute(f"select id, business_id, name, role, role_text, {', '.join(COLS)} from public.people {where} order by id").fetchall()
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out, changes = [], []
    for r in rows:
        pid, bid, name, role, text = r[:5]
        old = dict(zip(COLS, r[5:]))
        new = PN.parse(name, role, text)
        out.append({"id": pid, "business_id": bid, "name": name, "role": role, **new})
        changes.append((pid, new, old))

    os.makedirs(os.path.join(ROOT, "data", "reports"), exist_ok=True)
    rep = C.free_name(os.path.join(ROOT, "data", "reports", f"people_p2_{ts}.csv"))
    with open(rep, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()) if out else ["id"])
        w.writeheader(); w.writerows(out)

    n_np = sum(1 for o in out if not o["is_person"])
    lev = {}
    for o in out:
        if o["is_person"]:
            lev[o["seniority"]] = lev.get(o["seniority"], 0) + 1
    print(f"rows to fill: {len(out)}   people: {len(out) - n_np}   not a person (marked, kept): {n_np}")
    print("seniority:", ", ".join(f"{k} {lev[k]}" for k in PN.SENIORITY if k in lev))
    print("with first + last name:", sum(1 for o in out if o["is_person"] and o["first_name"] and o["last_name"]))
    print("report:", rep)
    if not a.apply:
        print("DRY RUN: nothing written. Add --apply to write.")
        return

    bak_dir = os.path.join(ROOT, "data", "backups")
    os.makedirs(bak_dir, exist_ok=True)
    bak = C.free_name(os.path.join(bak_dir, f"people_p2_before_{ts}.csv"))
    with open(bak, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["id"] + COLS)
        for pid, _, old in changes:
            w.writerow([pid] + [old[c] for c in COLS])
    print("backup:", bak)
    size = lambda: round(db.execute("select pg_database_size(current_database())").fetchone()[0] / 1048576, 1)
    size0 = size()
    with db.transaction():
        cur = db.cursor()
        for i in range(0, len(changes), 200):
            part = changes[i:i + 200]
            cur.executemany(
                "update public.people set prefix=%s, first_name=%s, last_name=%s, title=%s, seniority=%s, "
                "is_person=%s, not_person_reason=%s, name_parsed_at=now() where id=%s",
                [(n["prefix"], n["first_name"], n["last_name"], n["title"], n["seniority"], n["is_person"],
                  n["not_person_reason"], pid) for pid, n, _ in part])
    print(f"updated {len(changes)} rows")
    print(f"database size {size0} -> {size()} MB (limit 400 MB)")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      people_p2.py --apply: {len(changes)} people rows, P2 columns only, backup {os.path.basename(bak)}\n")


if __name__ == "__main__":
    main()
