"""
Switch businesses to YOUR new category list (category_items: G0001 / O0001).

    python category_switch.py           dry run: reads everything, writes a report, changes NOTHING in the database
    python category_switch.py --apply   CSV backup, then fills businesses.category_item_id (only that column),
                                        then VACUUM (ANALYZE) businesses; final_category_id is never changed
    python category_switch.py --auto    for the worker / after a Google or Overture load: same rules, but writes ONLY
                                        rows whose subcategory is new or changed, backs up just those rows,
                                        no big report, no vacuum (small updates)

The category of a business is decided by the SEARCH KEYWORD (Collect page): a keyword is the 3rd level of your list
(Business Category > Subcategory > Keyword). Google's own category text is only a tag (businesses.google_category).
A business that was already in the database (an Overture row Google merged into, source "both") keeps its own.
For every business that is not merged away, the first rule that works gives its new subcategory:
  0 your choice      the Google category text was set by an admin on the Categories page (category_google_map)
  1 search keyword   NEW Google businesses (source google): the subcategory of the FIRST keyword that found it
                     (business_keywords.found_at; a later search with another keyword does not move it)
  2 overture         businesses.overture_category (official Overture id) -> category_overture -> subcategory
  3 old name         the old category's name (final_categories.name) = a keyword / name of one of your subcategories
  4 old via overture the old category's Overture ids (category_map) -> category_overture -> subcategory
  5 search keyword   a "both" row with no Overture category: the first keyword that found it
  6 google tag       only when nothing above works: Google's category text = a keyword / name of a subcategory
  7 (none)           not matched: listed in the report
Names are compared the same way as in the merge (case, plural, & / and, UK/US spelling ignored).
Report: data/reports/category_switch_dryrun_<time>.csv (one row per business) + summary on screen.
"""
import argparse
import csv
import datetime as dt
import os
from collections import Counter, defaultdict

import common as C
import run_sql
from category_merge_build import key

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--auto", action="store_true", help="only new / changed rows (used by the worker)")
    args = ap.parse_args()
    C.utf8_console()
    db = run_sql.connect()
    q = lambda sql, *a: db.execute(sql, a).fetchall()

    items = {i: (n, g) for i, n, g in q("select i.id, i.name, g.name from public.category_items i join public.category_groups g on g.id = i.group_id")}
    by_key = defaultdict(set)                      # normalised keyword / name -> subcategory ids
    for item_id, kw in q("select item_id, keyword from public.category_keywords"):
        by_key[key(kw)].add(item_id)
    for i, (n, _) in items.items():
        by_key[key(n)].add(i)
    by_ov = dict(q("select overture_id, item_id from public.category_overture"))
    old_name = dict(q("select final_id, name from public.final_categories"))
    old_ov = defaultdict(list)                     # old final id -> overture ids behind it
    for fid, src in q("select final_id, source_category from public.category_map where source = 'overture' and source_category <> ''"):
        old_ov[fid].append(src)

    tables = {r[0] for r in q("select table_name from information_schema.tables where table_schema = 'public'")}
    chosen = dict(q("select google_category, item_id from public.category_google_map")) if "category_google_map" in tables else {}
    kw_item = {}                                   # business id -> subcategory of the FIRST keyword that found it
    if q("select 1 from information_schema.columns where table_schema = 'public' and table_name = 'keywords' and column_name = 'category_item_id'"):
        for bid, it in q("""select distinct on (bk.business_id) bk.business_id, k.category_item_id
                            from public.business_keywords bk join public.keywords k on k.id = bk.keyword_id
                            where bk.match_via = 'google_search' and k.category_item_id is not null
                            order by bk.business_id, bk.found_at nulls last, bk.id"""):
            kw_item[bid] = it

    def by_text(t):
        hits = by_key.get(key(t)) if t else None
        if not hits:
            return None, ""
        return sorted(hits)[0], ("" if len(hits) == 1 else f"{len(hits)} subcategories have this name, took {sorted(hits)[0]}")

    rows = q("""select id, source, name, google_category, overture_category, final_category_id, category_item_id
                from public.businesses where merged_into_id is null order by id""")
    current = {r[0]: r[6] for r in rows}
    rows = [r[:6] for r in rows]
    out, rule_n, src_rule = [], Counter(), Counter()
    miss_g, miss_old = Counter(), Counter()
    for bid, source, name, gcat, ocat, fid in rows:
        item, rule, note = None, "", ""
        if gcat and gcat.strip().lower() in chosen:
            item, rule = chosen[gcat.strip().lower()], "0 your choice"
        if not item and source == "google" and bid in kw_item:
            item, rule = kw_item[bid], "1 search keyword"
        if not item and ocat and ocat in by_ov:
            item, rule = by_ov[ocat], "2 overture"
        if not item and fid:
            item, note = by_text(old_name.get(fid, ""))
            rule = "3 old name" if item else ""
            if not item:
                cand = Counter(by_ov[o] for o in old_ov.get(fid, []) if o in by_ov)
                if cand:
                    item, rule = cand.most_common(1)[0][0], "4 old via overture"
                    if len(cand) > 1:
                        note = f"old category covers {len(cand)} of your subcategories, took the most common"
        if not item and bid in kw_item:
            item, rule = kw_item[bid], "5 search keyword"
        if not item and gcat:
            item, note = by_text(gcat)
            rule = "6 google tag" if item else ""
        if not item:
            rule = "7 not matched"
            if gcat:
                miss_g[gcat] += 1
            if fid:
                miss_old[f"{fid} {old_name.get(fid, '')}"] += 1
        rule_n[rule] += 1
        src_rule[(source, rule)] += 1
        n, g = items.get(item, ("", ""))
        out.append({"business_id": bid, "source": source, "business": name, "google_category": gcat or "",
                    "overture_category": ocat or "", "old_category": f"{fid or ''} {old_name.get(fid, '')}".strip(),
                    "rule": rule, "new_subcategory_id": item or "", "new_subcategory": n, "new_business_category": g, "note": note})

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    if args.auto:
        return auto(db, out, current, rule_n, ts)
    os.makedirs(os.path.join(ROOT, "data", "reports"), exist_ok=True)
    rep = C.free_name(os.path.join(ROOT, "data", "reports", f"category_switch_dryrun_{ts}.csv"))
    with open(rep, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)

    total = len(out)
    print(f"businesses checked: {total:,}")
    for r in sorted(rule_n):
        print(f"  {r:22} {rule_n[r]:>7,}  ({rule_n[r] / total:.1%})")
    print("by source:")
    for s in ("google", "both", "overture"):
        parts = ", ".join(f"{r.split(' ', 1)[1]} {n:,}" for (src, r), n in sorted(src_rule.items()) if src == s)
        print(f"  {s:9} {parts}")
    top = Counter((o["new_business_category"]) for o in out if o["new_subcategory_id"])
    print("top new business categories:", ", ".join(f"{k} {v:,}" for k, v in top.most_common(10)))
    print("Google category text not matched:", ", ".join(f"{k} ({v})" for k, v in miss_g.most_common(15)) or "none")
    print("old categories not matched:", ", ".join(f"{k} ({v})" for k, v in miss_old.most_common(15)) or "none")
    print("report:", rep)
    if not args.apply:
        print("DRY RUN: nothing written to the database.")
        return

    # ---------------- apply ----------------
    size = lambda: round(db.execute("select pg_database_size(current_database())").fetchone()[0] / 1048576, 1)
    s0 = size()
    if s0 > 370:
        C.stop(f"database is {s0} MB: an update of every business could pass the 400 MB limit")
    bak = C.free_name(os.path.join(ROOT, "data", "backups", f"category_switch_before_{ts}.csv"))
    os.makedirs(os.path.dirname(bak), exist_ok=True)
    cur_vals = q("select id, final_category_id, category_item_id from public.businesses where merged_into_id is null order by id")
    with open(bak, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["id", "final_category_id", "category_item_id"]); w.writerows(cur_vals)
    print("backup:", bak)
    todo = [(o["business_id"], o["new_subcategory_id"]) for o in out if o["new_subcategory_id"]]
    with db.transaction():
        db.execute("create temp table _switch (id bigint primary key, item text not null) on commit drop")
        with db.cursor().copy("copy _switch (id, item) from stdin") as cp:
            for row in todo:
                cp.write_row(row)
        n = db.execute("""update public.businesses b set category_item_id = s.item
                          from _switch s
                          where b.id = s.id and b.category_item_id is distinct from s.item""").rowcount
    print(f"updated {n:,} businesses (category_item_id only)")
    db.execute("vacuum (analyze) public.businesses")
    print(f"database size {s0} -> {size()} MB (limit 400 MB)")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      category_switch.py --apply: businesses.category_item_id set on {n} rows "
                 f"(final_category_id unchanged), backup {os.path.basename(bak)}; vacuum analyze businesses\n")


def auto(db, out, current, rule_n, ts):
    """write only new / changed subcategories (backup of exactly those rows first)."""
    todo = [(o["business_id"], o["new_subcategory_id"]) for o in out
            if o["new_subcategory_id"] and current.get(o["business_id"]) != o["new_subcategory_id"]]
    left = rule_n.get("7 not matched", 0)
    if not todo:
        print(f"category switch: nothing new ({len(out):,} businesses checked, {left:,} have no category)")
        return
    s0 = round(db.execute("select pg_database_size(current_database())").fetchone()[0] / 1048576, 1)
    if s0 > 395:
        C.stop(f"database is {s0} MB: too close to the 400 MB limit, nothing written")
    bak = C.free_name(os.path.join(ROOT, "data", "backups", f"category_switch_auto_before_{ts}.csv"))
    os.makedirs(os.path.dirname(bak), exist_ok=True)
    with open(bak, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["id", "category_item_id_before", "category_item_id_new"])
        w.writerows((i, current.get(i) or "", new) for i, new in todo)
    with db.transaction():
        db.execute("create temp table _switch (id bigint primary key, item text not null) on commit drop")
        with db.cursor().copy("copy _switch (id, item) from stdin") as cp:
            for row in todo:
                cp.write_row(row)
        n = db.execute("""update public.businesses b set category_item_id = s.item
                          from _switch s
                          where b.id = s.id and b.category_item_id is distinct from s.item""").rowcount
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      category_switch.py --auto: category_item_id set on {n} new/changed rows, "
                 f"backup {os.path.basename(bak)}\n")
    print(f"category switch: {n:,} new/changed businesses got a subcategory ({left:,} have no category), backup {os.path.basename(bak)}")


if __name__ == "__main__":
    main()
