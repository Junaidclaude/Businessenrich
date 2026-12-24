"""
Keywords -> YOUR new category list (needs engine/sql/category_list_3.sql first).

    python keyword_switch.py           dry run: report only, changes NOTHING
    python keyword_switch.py --apply   CSV backup, then fills ONLY EMPTY values:
                                         keywords.category_item_id      (one subcategory per keyword)
                                         keyword_profiles.item_ids      (saved profiles: old categories -> new ones)
                                       then re-tags Overture rows for keywords that have a profile or Overture tags
                                       (engine_tag_overture: tags that no longer match are switched off, never deleted)

Rules for a keyword (first one that works, same name matching as category_switch.py):
  1 text        the keyword text = a keyword / name of one of your subcategories
  2 old name    its old category's name = a keyword / name of one of your subcategories
  3 old overture its old category's Overture ids -> category_overture -> most common subcategory
  - none        stays empty (an own keyword with no category, or nothing similar in your list)
Old values (final_category_id, final_category_ids) are never changed.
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
    args = ap.parse_args()
    C.utf8_console()
    db = run_sql.connect()
    q = lambda sql, *a: db.execute(sql, a).fetchall()
    have = {r[0] for r in q("select column_name from information_schema.columns where table_schema = 'public' "
                            "and table_name in ('keywords', 'keyword_profiles') and column_name in ('category_item_id', 'item_ids')")}
    if have != {"category_item_id", "item_ids"}:
        C.stop("run engine/sql/category_list_3.sql first (keywords.category_item_id / keyword_profiles.item_ids missing)")

    items = {i: (n, g) for i, n, g in q("select i.id, i.name, g.name from public.category_items i join public.category_groups g on g.id = i.group_id")}
    by_key = defaultdict(set)
    for item_id, kw in q("select item_id, keyword from public.category_keywords"):
        by_key[key(kw)].add(item_id)
    for i, (n, _) in items.items():
        by_key[key(n)].add(i)
    by_ov = dict(q("select overture_id, item_id from public.category_overture"))
    old_name = dict(q("select final_id, name from public.final_categories"))
    old_ov = defaultdict(list)
    for fid, src in q("select final_id, source_category from public.category_map where source = 'overture' and source_category <> ''"):
        old_ov[fid].append(src)

    def by_text(t):
        hits = by_key.get(key(t)) if t else None
        return sorted(hits)[0] if hits else None

    def from_old(fid):
        if not fid:
            return None, ""
        it = by_text(old_name.get(fid, ""))
        if it:
            return it, "2 old name"
        cand = Counter(by_ov[o] for o in old_ov.get(fid, []) if o in by_ov)
        return (cand.most_common(1)[0][0], "3 old overture") if cand else (None, "")

    # ---------------- keywords ----------------
    kws = q("select id, text, final_category_id, category_item_id from public.keywords where kind = 'KEYWORD' order by id")
    out, rule_n = [], Counter()
    for kid, text, fid, cur in kws:
        item, rule = by_text(text), "1 text"
        if not item:
            item, rule = from_old(fid)
        rule = rule if item else "- none"
        rule_n[rule] += 1
        n, g = items.get(item, ("", ""))
        out.append({"keyword_id": kid, "keyword": text, "old_category": f"{fid or ''} {old_name.get(fid, '')}".strip(),
                    "rule": rule, "new_subcategory_id": item or "", "new_subcategory": n, "new_business_category": g,
                    "now": cur or "", "write": "yes" if item and not cur else ""})

    # ---------------- profiles ----------------
    profs = q("select keyword_id, final_category_ids, item_ids from public.keyword_profiles order by keyword_id")
    prof_out = []
    for kid, fids, cur in profs:
        new = sorted({it for it in (from_old(f)[0] for f in (fids or [])) if it})
        prof_out.append((kid, fids, cur, new))

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(os.path.join(ROOT, "data", "reports"), exist_ok=True)
    rep = C.free_name(os.path.join(ROOT, "data", "reports", f"keyword_switch_dryrun_{ts}.csv"))
    with open(rep, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys())); w.writeheader(); w.writerows(out)

    print(f"keywords checked: {len(out):,}")
    for r in sorted(rule_n):
        print(f"  {r:16} {rule_n[r]:>6,}")
    todo = [(o["keyword_id"], o["new_subcategory_id"]) for o in out if o["write"]]
    print(f"keywords to fill (empty now): {len(todo):,}")
    for kid, fids, cur, new in prof_out:
        print(f"profile of keyword {kid}: old {fids} -> new {[f'{i} {items[i][0]}' for i in new]}"
              f"{'  (already set: ' + str(cur) + ', kept)' if cur is not None else ''}")
    retag = [r[0] for r in q("""select distinct k.id from public.keywords k
                                where k.kind = 'KEYWORD' and (exists (select 1 from public.keyword_profiles p where p.keyword_id = k.id)
                                   or exists (select 1 from public.business_keywords bk where bk.keyword_id = k.id
                                              and bk.match_via <> 'google_search' and bk.is_current)) order by 1""")]
    print("keywords to re-tag after apply:", retag)
    print("report:", rep)
    if not args.apply:
        print("DRY RUN: nothing written to the database.")
        return

    # ---------------- apply ----------------
    size = lambda: round(db.execute("select pg_database_size(current_database())").fetchone()[0] / 1048576, 1)
    s0 = size()
    if s0 > 390:
        C.stop(f"database is {s0} MB: too close to the 400 MB limit, nothing written")
    bak = C.free_name(os.path.join(ROOT, "data", "backups", f"keyword_switch_before_{ts}.csv"))
    os.makedirs(os.path.dirname(bak), exist_ok=True)
    with open(bak, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["table", "id", "column", "value_before"])
        w.writerows(("keywords", kid, "category_item_id", cur or "") for kid, _, _, cur in kws)
        w.writerows(("keyword_profiles", kid, "item_ids", "" if cur is None else "{" + ",".join(cur) + "}") for kid, _, cur, _ in prof_out)
        w.writerows(("business_keywords", f"{b}/{k}", "match_via+is_current", f"{v} {c}") for b, k, v, c in
                    q("select business_id, keyword_id, match_via, is_current from public.business_keywords "
                      "where match_via <> 'google_search' order by 2, 1"))
    print("backup:", bak)
    with db.transaction():
        db.execute("create temp table _kw (id bigint primary key, item text not null) on commit drop")
        with db.cursor().copy("copy _kw (id, item) from stdin") as cp:
            for row in todo:
                cp.write_row(row)
        n = db.execute("""update public.keywords k set category_item_id = s.item from _kw s
                          where k.id = s.id and k.category_item_id is null""").rowcount
        p = 0
        for kid, _, cur, new in prof_out:
            if cur is None:
                p += db.execute("update public.keyword_profiles set item_ids = %s where keyword_id = %s and item_ids is null",
                                (new, kid)).rowcount
    print(f"keywords filled: {n:,}; profiles filled: {p}")
    for kid in retag:
        print(f"re-tag keyword {kid}:", db.execute("select public.engine_tag_overture(%s)", (kid,)).fetchone()[0])
    print(f"database size {s0} -> {size()} MB (limit 400 MB)")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      keyword_switch.py --apply: keywords.category_item_id filled on {n}, "
                 f"profiles {p}, re-tagged {retag}, backup {os.path.basename(bak)}\n")


if __name__ == "__main__":
    main()
