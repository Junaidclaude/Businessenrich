"""
common.py - shared paths and helpers for the engine.

Re-uses (imports, does NOT change) loader/load_to_supabase.py (key reading, REST client, row builders) and
scripts/overture_collector.py (tiles, download, category rules).
The Supabase key is read ONLY from loader/.env by the loader's read_env() and is never printed.
"""

import json
import math
import os
import sys

ENGINE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(ENGINE)
STATE_DIR = os.path.join(ENGINE, "state")            # git-ignored
REPORTS = os.path.join(ROOT, "data", "reports")
SIZE_LIMIT_MB = 400.0                                  # refuse any load that would take the database above this

for p in (os.path.join(ROOT, "loader"), os.path.join(ROOT, "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import load_to_supabase as L        # noqa: E402  (loader: read_env, Supa, redact, business_row ...)

say, stop, redact = L.say, L.stop, L.redact


def utf8_console():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


ENV_FILE = os.path.join(ENGINE, ".env")   # engine keys ONLY from engine/.env


def read_env():
    """SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY from engine/.env. The key is never printed (blanked in errors)."""
    if not os.path.exists(ENV_FILE):
        stop("engine/.env not found. Copy engine/.env.example to engine/.env and fill in the two values.")
    vals = {}
    with open(ENV_FILE, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    url, key = vals.get("SUPABASE_URL", ""), vals.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key or "YOUR-PROJECT" in url or key in ("sb_secret_...", ""):
        stop("engine/.env must have SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY filled in")
    if not url.startswith("https://"):
        stop("SUPABASE_URL in engine/.env must start with https://")
    L._SECRET.append(key)          # so redact() blanks it out of any error text
    return url, key


def connect():
    url, key = read_env()
    return L.Supa(url, key)


def db_size_mb(db):
    return float(db.rpc("loader_db_size_mb", "database size", {}))


def location_file(cc):
    """data/locations/<CC>.xlsx if it exists, else the main folder (files are NOT moved)."""
    for p in (os.path.join(ROOT, "data", "locations", f"{cc}.xlsx"), os.path.join(ROOT, f"{cc}.xlsx")):
        if os.path.exists(p):
            return p
    return None


def free_name(path):
    """path, or path_2, path_3 ... if it exists (never overwrite)."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base}_{n}{ext}"):
        n += 1
    return f"{base}_{n}{ext}"


def km(lat1, lng1, lat2, lng2):
    r = math.radians
    a = math.sin(r(lat2 - lat1) / 2) ** 2 + math.cos(r(lat1)) * math.cos(r(lat2)) * math.sin(r(lng2 - lng1) / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(a)))


def load_state(name, default=None):
    p = os.path.join(STATE_DIR, name)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    return default


def save_state(name, data):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(os.path.join(STATE_DIR, name), "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
