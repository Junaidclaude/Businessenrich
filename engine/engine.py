"""
engine.py - the ENGINE (CLI). Phase A.

    python engine/engine.py --check     # READ-ONLY: connection, database size, row counts, and whether every
                                        # column / table / function from engine/sql/engine_schema_1.sql exists
    python engine/engine.py             # menu (comes after the SQL is run and locations are loaded)

The Supabase key is read only from loader/.env (never printed).
"""

import argparse
import sys

import common as C

NEEDED = {   # what engine_schema_1.sql adds: table -> columns to probe
    "locations": ["accuracy", "coord_flag", "state_code", "source_file"],
    "overture_tiles": ["id", "release", "country", "w", "s", "e", "n", "records", "local_file"],
    "overture_area_runs": ["id", "release", "selection", "rows_loaded", "raw_in_db", "db_size_mb_before",
                           "db_size_mb_after", "status"],
    "keyword_profiles": ["keyword_id", "final_category_ids", "name_words", "exclude_words"],
    "business_keywords": ["match_via"],
    "businesses": ["location_id"],
    # engine_jobs.sql
    "admins": ["user_id", "note"],
    "engine_settings": ["id", "size_limit_mb", "max_tile_w", "max_tile_h", "margin_deg", "poll_seconds",
                        "est_mb_per_1000_rows", "est_rows_per_location"],
    "jobs": ["id", "type", "keyword_id", "keyword_text", "selection", "status", "locations_total", "locations_done",
             "locations_failed", "tiles_total", "tiles_done", "rows_loaded", "error", "claimed_by", "heartbeat_at"],
    "job_locations": ["job_id", "location_id", "overture_status", "google_status", "overture_rows", "error"],
    "engine_heartbeat": ["worker_name", "last_seen", "state", "current_job_id", "message"],
    "location_stats": ["location_id", "overture_release", "overture_active", "google_done_at", "google_active",
                       "overture_rows", "google_rows", "matched"],
    "location_status": ["location_id", "country", "state", "city", "postcode", "overture_status", "overture_release",
                        "google_status", "overture_rows", "google_rows", "matched"],
}
# functions: name -> harmless test body (READ-ONLY calls; engine_claim_job is NOT called by --check)
FUNCTIONS = {"engine_location_status": {"p_country": "ZZ"},
             "engine_selection_summary": {"p_country": "ZZ"}}


def probe(db, path, params=None, method="GET", body=None):
    """one request that does NOT stop on an error: returns (status, short text). Read-only use only."""
    import json
    try:
        r = db.r.request(method, db.base + path, headers=dict(db.h), params=params,
                         data=json.dumps(body).encode() if body is not None else None, timeout=60)
    except Exception as e:  # noqa: BLE001
        return 0, C.redact(f"{type(e).__name__}: {e}")
    return r.status_code, C.redact(r.text[:300])


def _openapi_has(db, path):
    try:
        r = db.r.get(db.base + "/", headers=dict(db.h), timeout=60)
        return r.status_code == 200 and path in r.text
    except Exception:  # noqa: BLE001
        return False


def check():
    C.say("MODE: CHECK (read-only, writes nothing)")
    db = C.connect()
    C.say(f"key from engine/.env: {db.key_type} (value not shown)")
    C.say(f"database size: {C.db_size_mb(db)} MB (engine limit {C.SIZE_LIMIT_MB:.0f} MB)")
    C.say("")
    C.say("row counts:")
    for t in ("final_categories", "category_map", "locations", "keywords", "tasks", "businesses", "source_records",
              "field_sources", "social_profiles", "business_keywords", "business_merges"):
        C.say(f"   {t:20} {db.count(t)}")
    C.say("")
    C.say("engine_schema_1.sql items:")
    missing = 0
    for table, cols in NEEDED.items():
        st, txt = probe(db, f"/{table}", {"select": ",".join(cols), "limit": "1"})
        ok = st == 200
        missing += not ok
        C.say(f"   {'OK     ' if ok else 'MISSING'} {table}: {', '.join(cols)}" + ("" if ok else f"   (HTTP {st}: {txt[:160]})"))
    for fn, body in FUNCTIONS.items():
        st, txt = probe(db, f"/rpc/{fn}", method="POST", body=body)
        ok = st == 200
        missing += not ok
        C.say(f"   {'OK     ' if ok else 'MISSING'} function {fn}" + ("" if ok else f"   (HTTP {st}: {txt[:160]})"))
    # engine_claim_job exists? An OpenAPI lookup only (calling it could claim a job).
    ok = _openapi_has(db, "/rpc/engine_claim_job")
    missing += not ok
    C.say(f"   {'OK     ' if ok else 'MISSING'} function engine_claim_job (seen in the API description, not called)")
    st, txt = probe(db, "/engine_settings", {"select": "size_limit_mb", "id": "eq.1"})
    C.say(f"   engine_settings row: {txt if st == 200 else f'HTTP {st}'}")
    C.say(f"   admins: {db.count('admins')} row(s)")
    C.say("")
    if missing:
        C.say(f"CHECK: {missing} item(s) missing -> run engine/sql/engine_schema_1.sql in the Supabase SQL editor, "
              f"then run this check again.")
    else:
        C.say("CHECK OK: everything from engine_schema_1.sql and engine_jobs.sql exists.")
    return missing == 0


def main():
    ap = argparse.ArgumentParser(description="ENGINE")
    ap.add_argument("--check", action="store_true", help="read-only setup check")
    a = ap.parse_args()
    C.utf8_console()
    if a.check:
        sys.exit(0 if check() else 2)
    C.say("The menu comes in the next step of Phase A (after the SQL is run and the locations are loaded).")
    C.say("For now: python engine/engine.py --check")


if __name__ == "__main__":
    main()
