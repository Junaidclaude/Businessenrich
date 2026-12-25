"""
overture_area.py - the Overture part of an engine job (used by worker.py), plus the one-time ACT registration.

Reuses scripts/overture_collector.py (make_tiles, download_tile, clean_row, check_schema, load_categories,
latest_release, free_gb) and loader/load_to_supabase.py (business_row, field_source_rows, social_row, RPCs).
Neither file is changed. DuckDB only on local files. Raw Overture JSON is NOT stored in Supabase (source_records)
for new areas: the tile parquet stays on this PC.

Flow for one country group of a job:
  locations -> bbox (+margin; flagged points left out) -> tiles (max_tile_w x max_tile_h) -> skip tiles inside a
  finished tile of the same release + country -> download the rest one at a time (resume-safe: .done.json) ->
  register in overture_tiles -> process -> link each row to a location (postcode, else nearest <= 50 km) ->
  size check (refuse above engine_settings.size_limit_mb, max 400) -> load ONLY new / changed businesses ->
  location_stats (release + Overture rows) for every location inside the tiles.

    python engine/overture_area.py --register-act     # one time: ACT tile + ACT counts (ACT rows NOT changed)
"""

import argparse
import glob
import json
import math
import os
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

import common as C
import load_to_supabase as L
import overture_collector as OC
import social_filter as SF

TILES_DIR = OC.TILES_DIR
OUT_DIR = os.path.join(C.ROOT, "data", "overture", "engine_output")
NEAREST_KM = 50.0
BATCH = 500
COMPARE = ["name", "overture_category", "final_category_id", "is_business_like", "phone", "phone_e164",
           "other_phones", "email", "emails", "website_url", "domain", "other_websites", "address", "suburb",
           "state", "postcode", "country", "latitude", "longitude", "business_status"]


class JobError(Exception):
    """A problem that ends the job (message goes into jobs.error)."""


def _collector_stop(msg):     # overture_collector.stop() would end the whole worker: raise instead
    raise JobError(C.redact(msg))


OC.stop = _collector_stop


# ============================================================================================== REST helpers
def get_all(db, path, params, what):
    out, offset, page = [], 0, 1000
    while True:
        p = dict(params, limit=str(page), offset=str(offset))
        rows = db.call("GET", path, what, params=p).json()
        out.extend(rows)
        if len(rows) < page:
            return out
        offset += page


def patch(db, table, filters, body, what):
    return db.call("PATCH", f"/{table}", what, body=body, params=filters, prefer="return=representation").json()


def upsert_batches(db, table, rows, on_conflict, what):
    for i in range(0, len(rows), BATCH):
        db.upsert(table, rows[i:i + BATCH], on_conflict, f"{what} {i // BATCH + 1}")


def settings(db):
    rows = db.call("GET", "/engine_settings", "read engine_settings", params={"select": "*", "id": "eq.1"}).json()
    if not rows:
        raise JobError("engine_settings has no row (run engine/sql/engine_jobs.sql)")
    s = rows[0]
    s["size_limit_mb"] = min(float(s["size_limit_mb"]), C.SIZE_LIMIT_MB)   # never above 400
    return s


# ============================================================================================== geometry
def km_fast(lat1, lng1, lat2, lng2):
    x = math.radians(lng2 - lng1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return 6371.0 * math.hypot(x, y)


def inside(lat, lng, t):          # t = (w, s, e, n)
    return t[0] <= lng <= t[2] and t[1] <= lat <= t[3]


def bbox_of(points, margin):
    lats = [p[0] for p in points]
    lngs = [p[1] for p in points]
    return (round(min(lngs) - margin, 4), round(min(lats) - margin, 4),
            round(max(lngs) + margin, 4), round(max(lats) + margin, 4))


def contained(t, big):
    return big[0] <= t[0] and big[1] <= t[1] and t[2] <= big[2] and t[3] <= big[3]


class Locator:
    """Links an Overture row to a location: same postcode (nearest of them, <= 50 km), else nearest <= 50 km."""

    def __init__(self, locs):
        self.by_pc = defaultdict(list)
        self.grid = defaultdict(list)
        for l in locs:
            self.by_pc[l["postcode"]].append(l)
            self.grid[(int(math.floor(l["latitude"] * 10)), int(math.floor(l["longitude"] * 10)))].append(l)

    def find(self, lat, lng, postcode):
        if lat is None or lng is None:
            return None
        best, bd = None, NEAREST_KM
        for l in self.by_pc.get(postcode or "", []):
            d = km_fast(lat, lng, l["latitude"], l["longitude"])
            if d <= bd:
                best, bd = l, d
        if best:
            return best
        ci, cj = int(math.floor(lat * 10)), int(math.floor(lng * 10))
        for ring in range(0, 6):            # 0.1 deg cells, up to ~55 km
            for i in range(ci - ring, ci + ring + 1):
                for j in range(cj - ring, cj + ring + 1):
                    if max(abs(i - ci), abs(j - cj)) != ring:
                        continue
                    for l in self.grid.get((i, j), []):
                        d = km_fast(lat, lng, l["latitude"], l["longitude"])
                        if d <= bd:
                            best, bd = l, d
            if best and ring * 11.0 > bd:   # no closer cell can exist
                break
        return best


def locations_in(db, country, boxes):
    """locations of one country whose point is inside any of the boxes (w, s, e, n)."""
    out = {}
    for b in boxes:
        rows = get_all(db, "/locations", {
            "select": "id,country,state,city,postcode,latitude,longitude,coord_flag", "country": f"eq.{country}",
            "and": f"(longitude.gte.{b[0]},latitude.gte.{b[1]},longitude.lte.{b[2]},latitude.lte.{b[3]})",
            "order": "id"}, f"read {country} locations in tile")
        for r in rows:
            out[r["id"]] = r
    return list(out.values())


# ============================================================================================== processing
def read_tiles(files, country, release, log):
    """clean rows (collector rules) of one country from local tile files; border duplicates removed."""
    import duckdb
    files = [f.replace("\\", "/") for f in files]
    con = duckdb.connect()
    OC.check_schema(con, files)
    cat, flag_over = OC.load_categories()
    ctx = {"state": "__none__", "pc_states": {}, "place_states": {}, "cat": cat, "flag_over": flag_over,
           "release": release, "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    sql = """
        SELECT id, names."primary", taxonomy."primary", taxonomy.hierarchy, basic_category, operating_status,
               confidence, websites, emails, phones, socials, addresses, sources,
               (bbox.ymin + bbox.ymax) / 2, (bbox.xmin + bbox.xmax) / 2, version
        FROM read_parquet(?, union_by_name=true)
        QUALIFY row_number() OVER (PARTITION BY id ORDER BY version DESC NULLS LAST) = 1"""
    total = con.execute("SELECT count(*) FROM read_parquet(?, union_by_name=true)", [files]).fetchone()[0]
    rows, other = [], Counter()
    regions, pcs = Counter(), Counter()
    for r in con.execute(sql, [files]).fetchall():
        c = OC.clean_row(r, ctx)
        if c["country"] != country:
            other[c["country"] or "(blank)"] += 1
            continue
        regions[c["state_raw"] or "(blank)"] += 1
        pcs["with postcode" if c["postcode"] else "no postcode"] += 1
        rows.append(c)
    log(f"   tiles: {total:,} records ({len(files)} file(s)); unique in {country}: {len(rows):,}; "
        f"other countries: {dict(other.most_common(5))}")
    log(f"   real values check - address region: {dict(regions.most_common(8))}; postcode: {dict(pcs)}")
    return rows


# Overture gives NZ regions as ISO 3166-2 codes (seen in the real data: NZ-NSN, NZ-TAS, NZ-CAN ...).
# Mapped to the region names used in NZ.xlsx (admin_name1).
NZ_ISO = {"AUK": "Auckland", "BOP": "Bay of Plenty", "CAN": "Canterbury", "GIS": "Gisborne", "HKB": "Hawke's Bay",
          "MWT": "Manawatu-Wanganui", "MBH": "Marlborough", "NSN": "Nelson", "NTL": "Northland", "OTA": "Otago",
          "STL": "Southland", "TKI": "Taranaki", "TAS": "Tasman", "WKO": "Waikato", "WGN": "Wellington",
          "WTC": "West Coast"}


def norm_region(raw, country, states):
    """Overture region -> a location state name when it clearly matches one (AU-ACT -> ACT, NZ-NSN -> Nelson)."""
    r = (raw or "").strip()
    if not r:
        return ""
    if country == "AU":
        return OC.norm_state(r)
    up = r.upper()
    if up.startswith(country + "-"):
        up = up[len(country) + 1:]
    if country == "NZ" and up in NZ_ISO and NZ_ISO[up] in states:
        return NZ_ISO[up]
    for s in states:
        if s.upper() == up or s.upper() == r.upper():
            return s
    return ""


# ============================================================================================== loading
def comparable(row):
    out = []
    for k in COMPARE:
        v = row.get(k)
        if isinstance(v, float):
            v = round(v, 6)
        elif isinstance(v, (list, tuple)):
            v = tuple(v)
        elif v is None:
            v = None
        out.append(v)
    return tuple(out)


def existing_businesses(db, box):
    rows = get_all(db, "/businesses", {
        "select": "id,source,overture_id," + ",".join(COMPARE),
        "overture_id": "not.is.null", "merged_into_id": "is.null",
        "and": f"(longitude.gte.{box[0]},latitude.gte.{box[1]},longitude.lte.{box[2]},latitude.lte.{box[3]})",
        "order": "id"}, "read existing businesses in the area")
    return {r["overture_id"]: r for r in rows}


def ids_for(db, oids):
    out = {}
    oids = list(oids)
    for i in range(0, len(oids), 150):
        part = oids[i:i + 150]
        rows = db.call("GET", "/businesses", "read business ids", params={
            "select": "id,overture_id", "overture_id": "in.(" + ",".join(part) + ")",
            "merged_into_id": "is.null"}).json()
        for r in rows:
            out[r["overture_id"]] = r["id"]
    return out


# ============================================================================================== one country group
def run_country(db, job, country, locs, release, st, log, check_stop, set_progress):
    """locs: job locations of this country (dicts with location data). Returns a result dict."""
    res = {"country": country, "tiles_total": 0, "tiles_done": 0, "rows_in_area": 0, "rows_sent": 0,
           "new": 0, "changed": 0, "unchanged": 0, "tile_ids": [], "done_location_ids": [], "counts": {},
           "db_before": None, "db_after": None, "refused": ""}
    good = [l for l in locs if "outside_state" not in l["coord_flag"] and "shared_point" not in l["coord_flag"]]
    use = good or locs
    if not good:
        log(f"   {country}: every selected point is flagged; using them anyway for the area")
    margin = float(st["margin_deg"])
    box = bbox_of([(l["latitude"], l["longitude"]) for l in use], margin)
    tiles, nx, ny = OC.make_tiles(box, float(st["max_tile_w"]), float(st["max_tile_h"]))
    res["tiles_total"] = len(tiles)
    log(f"   {country}: {len(locs)} location(s); bbox W,S,E,N = {box}; {len(tiles)} tile(s) ({nx} x {ny})")
    # job counters add up over the countries of one job
    cur = db.call("GET", "/jobs", "job tile counters", params={"select": "tiles_total,tiles_done", "id": f"eq.{job['id']}"}).json()[0]
    base_done = cur["tiles_done"] or 0
    patch(db, "jobs", {"id": f"eq.{job['id']}"}, {"tiles_total": (cur["tiles_total"] or 0) + len(tiles)}, "job tiles_total")

    finished = db.call("GET", "/overture_tiles", "read finished tiles", params={
        "select": "id,w,s,e,n,local_file,country", "release": f"eq.{release}", "country": f"eq.{country}"}).json()
    tdir = os.path.join(TILES_DIR, release, country)
    os.makedirs(tdir, exist_ok=True)
    files, used_tiles = [], []
    for k, t in enumerate(tiles, 1):
        check_stop()
        cover = next((f for f in finished if contained(t, (f["w"], f["s"], f["e"], f["n"]))), None)
        if cover:
            log(f"   tile {k}/{len(tiles)} {OC.tile_name(t)}: already inside finished tile #{cover['id']}")
            if cover["local_file"]:
                p = os.path.join(C.ROOT, cover["local_file"])
                if not os.path.exists(p):
                    raise JobError(f"finished tile #{cover['id']} file is missing on this PC: {cover['local_file']}")
                files.append(p)
            used_tiles.append((cover["id"], (cover["w"], cover["s"], cover["e"], cover["n"])))
            res["tiles_done"] += 1
            patch(db, "jobs", {"id": f"eq.{job['id']}"}, {"tiles_done": base_done + res["tiles_done"]}, "job tiles_done")
            continue
        done_json = os.path.join(tdir, OC.tile_name(t) + ".done.json")
        if os.path.exists(done_json):
            log(f"   tile {k}/{len(tiles)} {OC.tile_name(t)}: downloaded earlier (resume)")
        else:
            if OC.free_gb(C.ROOT) < OC.MIN_FREE_GB:
                raise JobError(f"free disk space is below {OC.MIN_FREE_GB} GB")
            set_progress(f"{country}: downloading tile {k}/{len(tiles)}")
            log(f"   tile {k}/{len(tiles)} {OC.tile_name(t)}: downloading ({datetime.now():%H:%M:%S})")
            OC.download_tile(t, release, tdir, os.path.join(tdir, "download_log.txt"))
        with open(done_json, encoding="utf-8") as fh:
            d = json.load(fh)
        f = os.path.join(tdir, d["file"]) if d.get("file") else ""
        if f and not os.path.exists(f):
            raise JobError(f"{f} is marked done but the file is missing")
        row = {"release": release, "country": country, "w": t[0], "s": t[1], "e": t[2], "n": t[3],
               "records": d.get("records", 0), "bytes": d.get("bytes", 0),
               "local_file": os.path.relpath(f, C.ROOT).replace("\\", "/") if f else "",
               "seconds": d.get("seconds"), "command": d.get("command", ""), "finished_at": d.get("finished_at")}
        tid = db.call("POST", "/overture_tiles", "register tile", body=[row],
                      params={"on_conflict": "release,w,s,e,n", "select": "id"},
                      prefer="resolution=merge-duplicates,return=representation").json()[0]["id"]
        if f:
            files.append(f)
        used_tiles.append((tid, t))
        res["tiles_done"] += 1
        patch(db, "jobs", {"id": f"eq.{job['id']}"}, {"tiles_done": base_done + res["tiles_done"]}, "job tiles_done")
    res["tile_ids"] = [u[0] for u in used_tiles]
    boxes = [u[1] for u in used_tiles]

    check_stop()
    set_progress(f"{country}: processing")
    rows = read_tiles(files, country, release, log) if files else []
    area_locs = locations_in(db, country, boxes)
    states = sorted({l["state"] for l in area_locs})
    loc_by_id = {l["id"]: l for l in area_locs}
    finder = Locator(area_locs)
    counts, unlinked, region_used = Counter(), 0, Counter()
    for c in rows:
        l = finder.find(c["lat"], c["lng"], c["postcode"])
        c["location_id"] = l["id"] if l else None
        if l:
            counts[l["id"]] += 1
        else:
            unlinked += 1
        st_name = norm_region(c["state_raw"], country, states)
        region_used["region" if st_name else "nearest location" if l else "none"] += 1
        c["state"] = st_name or (l["state"] if l else c["state"])
    res["rows_in_area"] = len(rows)
    res["counts"] = counts
    log(f"   linked to a location: {len(rows) - unlinked:,}; not linked (> {NEAREST_KM:.0f} km): {unlinked:,}; "
        f"state taken from: {dict(region_used)}")

    # save the processed rows on this PC
    if rows:
        import pyarrow as pa
        import pyarrow.parquet as pq
        os.makedirs(os.path.join(OUT_DIR, release, country), exist_ok=True)
        out = C.free_name(os.path.join(OUT_DIR, release, country, f"job_{job['id']}.parquet"))
        schema = OC.arrow_schema().append(pa.field("location_id", pa.int64()))
        pq.write_table(pa.Table.from_pylist(rows, schema=schema), out)
        res["local_parquet"] = os.path.relpath(out, C.ROOT).replace("\\", "/")
        log(f"   processed file: {res['local_parquet']}")

    # only new / changed businesses are sent
    check_stop()
    send = []
    if rows:
        union = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        have = existing_businesses(db, union)
        for c in rows:
            b = L.business_row(c)
            old = have.get(c["id"])
            if old is None:
                res["new"] += 1
                send.append((c, b))
            elif old["source"] != "overture":
                res["unchanged"] += 1           # merged with Google: never overwritten here
            elif comparable(old) != comparable(b):
                res["changed"] += 1
                send.append((c, b))
            else:
                res["unchanged"] += 1
    log(f"   businesses: new {res['new']:,}, changed {res['changed']:,}, unchanged {res['unchanged']:,}")

    size0 = C.db_size_mb(db)
    res["db_before"] = size0
    est = len(send) * float(st["est_mb_per_1000_rows"]) / 1000.0
    log(f"   database size before: {size0} MB; estimate after: {size0 + est:.1f} MB (limit {st['size_limit_mb']:.0f} MB)")
    if size0 + est > st["size_limit_mb"]:
        res["refused"] = (f"REFUSED: loading {len(send):,} rows would take the database to about {size0 + est:.1f} MB, "
                          f"above the {st['size_limit_mb']:.0f} MB limit. Nothing was loaded.")
        res["db_after"] = size0
        return res

    if send:
        set_progress(f"{country}: loading {len(send):,} businesses")
        biz = [b for _, b in send]
        for i in range(0, len(biz), BATCH):
            check_stop()
            db.rpc("loader_upsert_businesses", f"businesses batch {i // BATCH + 1}", {"rows": biz[i:i + BATCH]})
        bid = ids_for(db, [c["id"] for c, _ in send])
        missing = [c["id"] for c, _ in send if c["id"] not in bid]
        if missing:
            raise JobError(f"{len(missing)} businesses not found after loading, e.g. {missing[:3]}")
        fs, soc = [], []
        for c, _ in send:
            fs.extend(L.field_source_rows(c, bid[c["id"]], None))
            seen = set()
            for u in c["socials"] or []:
                s = SF.fix_handle(L.social_row(u, bid[c["id"]]))
                if s and not SF.junk_reason(s) and (s["platform"], s["handle"]) not in seen:   # social_filter.py
                    seen.add((s["platform"], s["handle"]))
                    soc.append(s)
        for i in range(0, len(fs), BATCH):
            db.rpc("loader_upsert_field_sources", f"field_sources batch {i // BATCH + 1}", {"rows": fs[i:i + BATCH]})
        for i in range(0, len(soc), BATCH):
            db.rpc("loader_upsert_social_profiles", f"social_profiles batch {i // BATCH + 1}", {"rows": soc[i:i + BATCH]})
        log(f"   loaded: businesses {len(biz):,}, field_sources {len(fs):,}, social_profiles {len(soc):,} "
            f"(no raw JSON / source_records)")
    res["rows_sent"] = len(send)

    # location_stats: every location of this country inside the tiles is now Overture done
    stats = [{"location_id": l["id"], "overture_release": release, "overture_rows": counts.get(l["id"], 0),
              "last_job_id": job["id"]} for l in area_locs]
    upsert_batches(db, "location_stats", stats, "location_id", "location_stats")
    res["done_location_ids"] = [l["id"] for l in area_locs]
    size1 = C.db_size_mb(db)
    res["db_after"] = size1
    log(f"   location_stats: {len(stats)} location(s) marked Overture done ({release}); "
        f"database size: before {size0} MB -> after {size1} MB")
    if len(send) >= 1000 and size1 > size0:      # learn MB per 1000 rows for the next estimates
        mb = round((size1 - size0) / (len(send) / 1000.0), 3)
        patch(db, "engine_settings", {"id": "eq.1"}, {"est_mb_per_1000_rows": mb}, "update estimate")
        log(f"   estimate updated: {mb} MB per 1000 rows")

    db.call("POST", "/overture_area_runs", "log the run", body=[{
        "release": release, "country": country, "selection": {"job_id": job["id"], "locations": len(locs)},
        "bbox": list(box), "tile_ids": res["tile_ids"], "local_parquet": res.get("local_parquet", ""),
        "rows_in_area": len(rows), "rows_loaded": len(send), "raw_in_db": False,
        "db_size_mb_before": size0, "db_size_mb_after": size1, "status": "done",
        "note": f"job {job['id']}; new {res['new']}, changed {res['changed']}, unchanged {res['unchanged']}",
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}], prefer="return=minimal")
    return res


# ============================================================================================== ACT (one time)
def register_act():
    """ACT tile -> overture_tiles (country 'AU-ACT': only ACT rows were loaded from it) and ACT counts ->
    location_stats. Reads the loaded ACT file on this PC. Does NOT change any businesses row."""
    C.utf8_console()
    db = C.connect()
    release = L.RELEASE
    done = glob.glob(os.path.join(TILES_DIR, release, "ACT", "*.done.json"))
    if len(done) != 1:
        C.stop(f"expected 1 ACT .done.json, found {len(done)}")
    with open(done[0], encoding="utf-8") as fh:
        d = json.load(fh)
    t = tuple(d["tile"])
    f = os.path.join(os.path.dirname(done[0]), d["file"])
    size0 = C.db_size_mb(db)
    C.say(f"database size before: {size0} MB")
    db.upsert("overture_tiles", [{
        "release": release, "country": "AU-ACT", "w": t[0], "s": t[1], "e": t[2], "n": t[3],
        "records": d["records"], "bytes": d["bytes"], "local_file": os.path.relpath(f, C.ROOT).replace("\\", "/"),
        "seconds": d["seconds"], "command": d["command"], "finished_at": d["finished_at"]}],
        "release,w,s,e,n", "register ACT tile")
    C.say(f"overture_tiles: ACT tile {t} registered (country 'AU-ACT' = only ACT rows were loaded from it)")

    import duckdb
    master = L.MASTER_PARQUET
    rows = duckdb.connect().execute("SELECT id, lat, lng, postcode FROM read_parquet(?)",
                                    [master.replace("\\", "/")]).fetchall()
    locs = [l for l in get_all(db, "/locations", {
        "select": "id,state,city,postcode,latitude,longitude,coord_flag", "country": "eq.AU", "state": "eq.ACT",
        "order": "id"}, "read ACT locations")]
    in_tile = [l for l in locs if inside(l["latitude"], l["longitude"], t)]
    out_tile = [l for l in locs if l not in in_tile]
    finder = Locator(in_tile)
    counts, unlinked = Counter(), 0
    for _id, lat, lng, pc in rows:
        l = finder.find(lat, lng, pc)
        if l:
            counts[l["id"]] += 1
        else:
            unlinked += 1
    stats = [{"location_id": l["id"], "overture_release": release, "overture_rows": counts.get(l["id"], 0)}
             for l in in_tile]
    upsert_batches(db, "location_stats", stats, "location_id", "ACT location_stats")
    size1 = C.db_size_mb(db)
    C.say(f"ACT file {os.path.relpath(master, C.ROOT)}: {len(rows):,} rows -> linked {len(rows) - unlinked:,}, "
          f"not linked {unlinked:,}")
    C.say(f"ACT locations: {len(locs)}; inside the tile (marked Overture done): {len(in_tile)}; outside: "
          f"{[(l['postcode'], l['city']) for l in out_tile]}")
    C.say(f"sum of ACT counts written: {sum(s['overture_rows'] for s in stats):,}")
    C.say(f"database size: before {size0} MB -> after {size1} MB")
    C.say("No businesses / source_records row was changed.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--register-act", action="store_true")
    if ap.parse_args().register_act:
        register_act()
    else:
        print("usage: python engine/overture_area.py --register-act   (jobs are run by engine/worker.py)")
