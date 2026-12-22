"""link_locations.py - fill businesses.location_id where it is empty (Overture rows).

Why: the Overture loader works out each row's location (overture_area.Locator: same postcode nearest <= 50 km,
else nearest <= 50 km) but only used it for the counts in location_stats; businesses.location_id stayed empty.
Per-location keyword counts (Overture match, Coverage page, Companies filters) need it.

Rules:
- Only rows with location_id IS NULL are touched, and only that one column (never overwritten).
- Same Locator as the Overture load, with all locations of the row's country.
- Dry run by default (shows what would be linked); --apply writes in one transaction, size before / after.
- Secrets only from engine/.env (run_sql.connect).

Usage:  python engine/link_locations.py            (dry run)
        python engine/link_locations.py --apply
"""
import argparse
import time
from collections import Counter, defaultdict

import common as C
import overture_area as OA
import run_sql as R


def plan(conn):
    rows = conn.execute("""select id, country, postcode, latitude, longitude from public.businesses
                           where location_id is null and merged_into_id is null""").fetchall()
    by_country = defaultdict(list)
    for r in rows:
        by_country[r[1] or ""].append(r)
    out, stats = [], Counter()
    for country, rs in by_country.items():
        locs = [dict(id=l[0], state=l[1], city=l[2], postcode=l[3], latitude=l[4], longitude=l[5])
                for l in conn.execute("""select id, state, city, postcode, latitude, longitude from public.locations
                                         where country = %s and latitude is not null""", (country,)).fetchall()]
        finder = OA.Locator(locs)
        for bid, _c, pc, lat, lng in rs:
            l = finder.find(lat, lng, (pc or "").strip())
            if l:
                out.append((bid, l["id"]))
                stats[f"{country} linked"] += 1
            else:
                stats[f"{country} no location within {OA.NEAREST_KM:g} km"] += 1
    return rows, out, stats


def main():
    ap = argparse.ArgumentParser(description="fill businesses.location_id where empty")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    conn = R.connect()
    t0 = time.time()
    rows, links, stats = plan(conn)
    C.say(f"rows without a location: {len(rows):,}")
    for k, v in sorted(stats.items()):
        C.say(f"   {k}: {v:,}")
    if not a.apply:
        C.say("DRY RUN: nothing was written. Add --apply to write.")
        return
    if not links:
        C.say("nothing to link")
        return
    before = R.size_mb(conn)
    if before >= C.SIZE_LIMIT_MB:
        C.stop(f"database is {before} MB (limit {C.SIZE_LIMIT_MB} MB): nothing written")
    import csv, os
    from datetime import datetime
    bdir = os.path.join(C.ROOT, "data", "backups")
    os.makedirs(bdir, exist_ok=True)
    bpath = os.path.join(bdir, f"link_locations_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(bpath, "x", newline="", encoding="utf-8") as fh:     # undo: set location_id = null for these ids
        w = csv.writer(fh)
        w.writerow(["business_id", "location_id_before", "location_id_after"])
        w.writerows([(bid, "", loc) for bid, loc in links])
    C.say(f"backup (before any write): {os.path.relpath(bpath, C.ROOT)}")
    n = 0
    with conn.transaction():
        cur = conn.cursor()
        for i in range(0, len(links), 2000):
            part = links[i:i + 2000]
            cur.execute("""update public.businesses b set location_id = v.loc
                           from (select unnest(%s::bigint[]) as id, unnest(%s::bigint[]) as loc) v
                           where b.id = v.id and b.location_id is null""",
                        ([p[0] for p in part], [p[1] for p in part]))
            n += cur.rowcount
    after = R.size_mb(conn)
    C.say(f"linked {n:,} rows in {time.time() - t0:.0f} s. Database size {before} MB -> {after} MB")


if __name__ == "__main__":
    main()
