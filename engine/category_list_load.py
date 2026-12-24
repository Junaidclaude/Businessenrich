"""
Load YOUR category list into the database (tables from sql/category_list_1.sql).

    python category_list_load.py            dry run: reads the file, shows counts and problems, writes nothing
    python category_list_load.py --apply    inserts / updates the 4 category_* tables (nothing is deleted)

Reads data/categories/category_list_final.xlsx (the file you checked):
  sheet "2 Final merged" -> category_groups, category_items, category_keywords
  sheet "3 Overture"     -> category_overture (every official Overture category: row No., result, subcategory)
Business Category IDs: C01 ... in the order of sheet 2 (your 77 first, then the new ones from Overture).
A keyword cell with commas ("Airplane, plane") becomes one keyword per word group.
The old category system (final_categories, businesses.final_category_id) is not touched.
"""
import argparse
import csv
import datetime as dt
import os
import re

from openpyxl import load_workbook
from openpyxl.styles import fills as _fills

# files saved by PlanMaker carry an extra colour detail ("extLst") the reader does not know: ignore it (colours only)
_orig_fill = _fills.PatternFill._from_tree.__func__


def _fill_from_tree(cls, el):
    for child in list(el):
        if child.tag.endswith("extLst"):
            el.remove(child)
    el.attrib.pop("extLst", None)
    return _orig_fill(cls, el)


_fills.PatternFill._from_tree = classmethod(_fill_from_tree)

import common as C
import run_sql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(ROOT, "data", "categories", "category_list_final.xlsx")
TAX = os.path.join(ROOT, "data", "overture", "overture_taxonomy", "2026-09-23.0_taxonomy.csv")
NEW_MARK = "(NEW category from Overture)"


def read():
    wb = load_workbook(FILE, read_only=True)
    groups, items, kws, problems = {}, {}, [], []
    for r in wb["2 Final merged"].iter_rows(min_row=2, values_only=True):
        cat, sub, kw, fid, frm, ovrow, why = (list(r) + [None] * 7)[:7]
        if cat and not sub:                                   # title row
            name = str(cat).replace(NEW_MARK, "").strip()
            if name not in groups:
                groups[name] = {"id": f"C{len(groups) + 1:02d}", "name": name,
                                "source": "overture" if NEW_MARK in str(cat) else "google", "sort": len(groups) + 1}
            continue
        if not (cat and sub and fid):
            continue
        cat, sub, fid, frm = str(cat).strip(), str(sub).strip(), str(fid).strip(), str(frm or "").strip()
        g = groups.get(cat)
        if not g:
            problems.append(f"{fid}: business category {cat!r} has no title row"); continue
        if frm == "Similar from Overture":
            kws.append({"item_id": fid, "keyword": str(kw).strip(), "source": "similar", "overture_row": str(ovrow or "")})
            continue
        if fid in items:
            problems.append(f"{fid}: appears twice"); continue
        items[fid] = {"id": fid, "group_id": g["id"], "name": sub, "source": "google" if fid.startswith("G") else "overture",
                      "overture_same": str(ovrow or "") if frm == "Google + Overture" else "",
                      "note": str(why or "") if fid.startswith("O") else "", "sort": len(items) + 1}
        for k in [x.strip() for x in str(kw or sub).split(",") if x.strip()]:
            kws.append({"item_id": fid, "keyword": k, "source": "google" if fid.startswith("G") else "overture", "overture_row": ""})
    tax = {r["primary"]: r for r in csv.DictReader(open(TAX, encoding="utf-8-sig"))}
    ov = []
    for r in wb["3 Overture"].iter_rows(min_row=2, values_only=True):
        grp, name, _, row_no, oid, result, grow, _ = (list(r) + [None] * 8)[:8]
        if not (name and row_no and oid):
            continue
        result = {"Same": "same", "Similar": "similar", "New": "new"}.get(str(result), "")
        item = str(grow) if result in ("same", "similar") else str(row_no)
        if item not in items:
            problems.append(f"Overture {row_no} {oid}: its subcategory {item} is not in sheet 2"); continue
        t = tax.get(str(oid), {})
        ov.append({"overture_id": str(oid), "overture_row": str(row_no), "name": str(name), "group_name": str(grp or ""),
                   "path": t.get("taxonomy", ""), "level": int(t["level"]) if t.get("level") else None,
                   "result": result, "item_id": item})
    # keyword order + de-duplicate (same keyword twice in one subcategory)
    seen, out = set(), []
    for k in kws:
        if k["item_id"] not in items:
            problems.append(f"keyword {k['keyword']!r}: subcategory {k['item_id']} not found"); continue
        key = (k["item_id"], k["keyword"].lower())
        if key not in seen:
            seen.add(key); k["sort"] = len(out) + 1; out.append(k)
    return list(groups.values()), list(items.values()), out, ov, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    groups, items, kws, ov, problems = read()
    print(f"file: {FILE}")
    print(f"business categories {len(groups)} (from Google {sum(g['source'] == 'google' for g in groups)}, "
          f"new from Overture {sum(g['source'] == 'overture' for g in groups)})")
    print(f"subcategories {len(items)} (Google {sum(i['source'] == 'google' for i in items)}, new from Overture "
          f"{sum(i['source'] == 'overture' for i in items)}) | keywords {len(kws)} (similar {sum(k['source'] == 'similar' for k in kws)})")
    print(f"Overture categories {len(ov)}: " + ", ".join(f"{r} {sum(o['result'] == r for o in ov)}" for r in ("same", "similar", "new")))
    print("problems:", len(problems)); [print("  ", p) for p in problems[:20]]
    if problems:
        C.stop("fix the problems above first (nothing written)")
    if not a.apply:
        print("DRY RUN: nothing written. Add --apply to write.")
        return
    db = run_sql.connect()
    size = lambda: round(db.execute("select pg_database_size(current_database())").fetchone()[0] / 1048576, 1)
    s0 = size()
    if s0 > 395:
        C.stop(f"database is {s0} MB: too close to the 400 MB limit")
    with db.transaction():
        cur = db.cursor()
        cur.executemany("""insert into public.category_groups (id, name, source, sort) values (%(id)s, %(name)s, %(source)s, %(sort)s)
                           on conflict (id) do update set name = excluded.name, source = excluded.source, sort = excluded.sort""", groups)
        cur.executemany("""insert into public.category_items (id, group_id, name, source, overture_same, note, sort)
                           values (%(id)s, %(group_id)s, %(name)s, %(source)s, %(overture_same)s, %(note)s, %(sort)s)
                           on conflict (id) do update set group_id = excluded.group_id, name = excluded.name, source = excluded.source,
                             overture_same = excluded.overture_same, note = excluded.note, sort = excluded.sort""", items)
        cur.executemany("""insert into public.category_keywords (item_id, keyword, source, overture_row, sort)
                           values (%(item_id)s, %(keyword)s, %(source)s, %(overture_row)s, %(sort)s)
                           on conflict (item_id, lower(keyword)) do nothing""", kws)
        cur.executemany("""insert into public.category_overture (overture_id, overture_row, name, group_name, path, level, result, item_id)
                           values (%(overture_id)s, %(overture_row)s, %(name)s, %(group_name)s, %(path)s, %(level)s, %(result)s, %(item_id)s)
                           on conflict (overture_id) do update set overture_row = excluded.overture_row, name = excluded.name,
                             group_name = excluded.group_name, path = excluded.path, level = excluded.level,
                             result = excluded.result, item_id = excluded.item_id""", ov)
    counts = {t: db.execute(f"select count(*) from public.{t}").fetchone()[0]
              for t in ("category_groups", "category_items", "category_keywords", "category_overture")}
    print("in database now:", counts)
    print(f"database size {s0} -> {size()} MB (limit 400 MB)")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      category_list_load.py --apply: {counts} (insert/update only)\n")


if __name__ == "__main__":
    main()
