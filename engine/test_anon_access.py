"""
test_anon_access.py - proves that a visitor WITHOUT login (publishable key only, from web/.env.local) gets nothing
from the engine tables, the location_status view and the engine functions. READ-ONLY: it only tries to read /
call; nothing is written (the function calls are refused before they run).

    python engine/test_anon_access.py

PASS for an item = HTTP 401/403/404 (permission error / not visible) OR HTTP 200 with an empty list.
The publishable key is public by design; it is still not printed.
"""

import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = os.path.join(ROOT, "web", ".env.local")

TABLES = ["admins", "engine_settings", "jobs", "job_locations", "engine_heartbeat", "location_stats",
          "location_status", "overture_tiles", "overture_area_runs", "keyword_profiles", "locations", "businesses"]
RPCS = [("engine_claim_job", {"p_worker": "anon-test"}),
        ("engine_selection_summary", {"p_country": "NZ"}),
        ("engine_location_status", {"p_country": "NZ"}),
        ("is_admin", {}),
        ("engine_create_job", {"p_type": "overture", "p_country": "NZ"}),
        ("engine_estimate_input", {"p_country": "NZ"}),
        ("engine_location_groups", {}),
        ("engine_db_size_mb", {}),
        ("loader_db_size_mb", {})]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    vals = {}
    with open(ENV, encoding="utf-8-sig") as fh:
        for line in fh:
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.strip().split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    url = vals["NEXT_PUBLIC_SUPABASE_URL"].rstrip("/") + "/rest/v1"
    key = vals["NEXT_PUBLIC_SUPABASE_ANON_KEY"]
    if key.startswith("sb_secret_"):
        print("STOP: web/.env.local holds a SECRET key - it must hold the publishable key")
        sys.exit(1)
    h = {"apikey": key, "User-Agent": "scrping-anon-test/1.0"}
    if key.startswith("eyJ"):
        h["Authorization"] = "Bearer " + key
    print(f"key type: {'publishable (sb_publishable_)' if key.startswith('sb_publishable_') else 'legacy anon JWT' if key.startswith('eyJ') else 'unknown'} (not shown); NO login")
    fails = 0
    print("\nTABLES / VIEW (GET ?select=*&limit=1):")
    for t in TABLES:
        r = requests.get(f"{url}/{t}", headers=h, params={"select": "*", "limit": "1"}, timeout=30)
        body = r.text.strip()
        ok = r.status_code in (401, 403, 404) or (r.status_code == 200 and body == "[]")
        fails += not ok
        msg = ""
        try:
            j = r.json()
            msg = j.get("message", "") if isinstance(j, dict) else f"{len(j)} rows"
        except ValueError:
            msg = body[:80]
        print(f"   {'PASS' if ok else 'FAIL'}  {t:20} HTTP {r.status_code}  {msg[:110]}")
    print("\nFUNCTIONS (POST /rpc/...):")
    for fn, body in RPCS:
        r = requests.post(f"{url}/rpc/{fn}", headers=dict(h, **{"Content-Type": "application/json"}),
                          data=json.dumps(body), timeout=30)
        ok = r.status_code in (401, 403, 404)
        fails += not ok
        try:
            j = r.json()
            msg = j.get("message", "") if isinstance(j, dict) else json.dumps(j)[:80]
        except ValueError:
            msg = r.text[:80]
        print(f"   {'PASS' if ok else 'FAIL'}  {fn:26} HTTP {r.status_code}  {msg[:110]}")
    print("\nRESULT: " + ("ALL PASS - without login nothing can be read or called" if not fails
                          else f"{fails} FAIL(S) - see above"))
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
