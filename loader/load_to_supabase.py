"""
load_to_supabase.py - load the category list and the Overture ACT businesses into the Supabase database.

    python loader/load_to_supabase.py            # = --dry-run: read files, check them against the schema,
                                                 #   show counts + 5 sample rows per table. Writes NOTHING,
                                                 #   does not connect to anything.
    python loader/load_to_supabase.py --apply    # really write (upserts: re-running creates no duplicates)

Before --apply:
  1. docs/supabase_schema.sql and then loader/loader_setup.sql must have been run in the Supabase SQL editor.
  2. loader/.env must hold SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (copy loader/.env.example).
     The key is read only from loader/.env and is never printed, logged or written anywhere.

Order: final_categories -> category_map -> businesses -> source_records -> field_sources -> social_profiles.
Batches of 500; temporary errors (network, 429, 5xx) are retried up to 3 times; any other error stops the run
with the full message. Uses only the Supabase REST API (Python "requests"; no other package).
"""

import argparse
import csv
import glob
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from urllib.parse import urlsplit, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ENV_FILE = os.path.join(HERE, ".env")
SCHEMA_SQL = os.path.join(ROOT, "docs", "supabase_schema.sql")
SETUP_SQL = os.path.join(HERE, "loader_setup.sql")
CAT_DIR = os.path.join(ROOT, "data", "categories")
IDS_CSV = os.path.join(CAT_DIR, "category_ids.csv")
MAPPING_CSV = os.path.join(CAT_DIR, "category_mapping_4.csv")
OVERRIDES_CSV = os.path.join(CAT_DIR, "category_overrides.csv")
TAXONOMY_CSV = os.path.join(ROOT, "data", "overture", "overture_taxonomy", "2026-09-23.0_taxonomy.csv")
RELEASE = "2026-12-16.0"
STATE = "ACT"
MASTER_PARQUET = os.path.join(ROOT, "data", "overture", "overture_state_output", f"overture_{STATE}_{RELEASE}_2.parquet")
TILES_GLOB = os.path.join(ROOT, "data", "overture", "overture_tiles", RELEASE, STATE, "tile_*.parquet")
MAPPING_VERSION = "2026-12-22_v4"     # = category_mapping_4.csv
BATCH = 500
RETRIES = 3
TEMPORARY_HTTP = {408, 425, 429, 500, 502, 503, 504}

_SECRET = []   # the key, only to blank it out of any error text


def say(text=""):
    print(text, flush=True)


def redact(text):
    text = str(text)
    for s in _SECRET:
        if s:
            text = text.replace(s, "***")
    return text


def stop(msg):
    say("")
    say("STOPPED: " + redact(msg))
    sys.exit(1)


# =============================================================================================== schema
def parse_schema():
    """{table: {column: sql_type_text}} from supabase_schema.sql, plus columns added in loader_setup.sql."""
    tables = {}
    sql = open(SCHEMA_SQL, encoding="utf-8").read()
    for m in re.finditer(r"create table public\.(\w+) \((.*?)\n\);", sql, re.S):
        cols = {}
        for line in m.group(2).split("\n"):
            line = line.strip()
            w = re.match(r"([a-z_][a-z0-9_]*)\s+(.*)", line)
            if not w or w.group(1) in ("constraint", "check", "unique", "primary", "foreign"):
                continue
            cols[w.group(1)] = w.group(2)
        tables[m.group(1)] = cols
    added = []
    if os.path.exists(SETUP_SQL):
        for t, c, rest in re.findall(r"alter table public\.(\w+) add column if not exists (\w+) ([^;]+);",
                                     open(SETUP_SQL, encoding="utf-8").read()):
            tables.setdefault(t, {})[c] = rest
            added.append(f"{t}.{c}")
    return tables, added


def allowed_values(sql_text, column):
    m = re.search(column + r"\s+in\s*\(([^)]*)\)", sql_text)
    return set(re.findall(r"'([^']*)'", m.group(1))) if m else None


# =============================================================================================== helpers
def tf(v):
    return {"True": True, "False": False, "true": True, "false": False}.get(str(v).strip(), None)


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def chunks(rows, n=BATCH):
    for i in range(0, len(rows), n):
        yield i // n + 1, rows[i:i + n]


def clean_json(v):
    """make DuckDB values JSON-safe (NaN -> None, bytes/dates -> text)."""
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, dict):
        return {str(k): clean_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean_json(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


# =============================================================================================== categories
def build_categories():
    mapping = read_csv(MAPPING_CSV)
    ids = read_csv(IDS_CSV)
    if not ids or set(ids[0]) != {"key", "id"}:
        stop(f"category_ids.csv: expected columns key,id; found {list(ids[0]) if ids else 'nothing'}")
    flag_over = {}
    if os.path.exists(OVERRIDES_CSV):
        for r in read_csv(OVERRIDES_CSV):
            if (r.get("final_id") or "").strip() and (r.get("is_business_like") or "").strip():
                flag_over[r["final_id"].strip()] = r
    tax = {r["primary"]: r for r in read_csv(TAXONOMY_CSV)} if os.path.exists(TAXONOMY_CSV) else {}

    finals = {}
    for r in mapping:
        if r["source"] == "google":
            parts = r["source_path"].split(" > ")
            lvl = r["source_level"]
            finals[r["source_id"]] = {
                "final_id": r["source_id"], "name": r["source_display_name"] or r["source_category"],
                "origin": "google_base", "google_level": lvl,
                "google_primary": parts[0] if parts else "",
                "google_subcategory": parts[1] if lvl in ("subcategory", "specific") and len(parts) > 1 else "",
                "overture_hierarchy": "", "is_business_like": tf(r["source_is_business_like"]),
                "business_flag_reason": "", "duplicate_of": r["final_id"] if r["match_type"] == "duplicate" else None,
                "flag_note": "" if r["reason"] == "your Google category" else r["reason"],
                "decided_by": "claude", "is_active": True}
    for r in mapping:
        if r["source"] == "overture" and r["final_origin"] == "overture_added" and r["match_type"] == "added":
            finals[r["final_id"]] = {
                "final_id": r["final_id"], "name": r["final_name"], "origin": "overture_added", "google_level": "",
                "google_primary": "", "google_subcategory": "", "overture_hierarchy": r["source_path"],
                "is_business_like": tf(r["final_is_business_like"]), "business_flag_reason": "",
                "duplicate_of": None, "flag_note": "", "decided_by": r["decided_by"] or "claude", "is_active": True}
    for fid, o in flag_over.items():
        if fid in finals:
            finals[fid]["is_business_like"] = tf(o["is_business_like"])
            finals[fid]["business_flag_reason"] = o.get("note", "") or "your override"
            finals[fid]["decided_by"] = "user"
    # IDs reserved in category_ids.csv but not used by mapping 4 -> inactive rows (IDs never re-used)
    inactive = 0
    for r in ids:
        if r["id"] in finals:
            continue
        key = r["key"]
        prim = key.split("|", 1)[1] if key.startswith("overture|") else ""
        t = tax.get(prim, {})
        finals[r["id"]] = {
            "final_id": r["id"], "name": t.get("displayName") or prim or key, "origin":
            "overture_added" if r["id"].startswith("O") else "google_base", "google_level": "",
            "google_primary": "", "google_subcategory": "", "overture_hierarchy": t.get("taxonomy", "") if t else "",
            "is_business_like": True, "business_flag_reason": "not used by category_mapping_4 (ID reserved)",
            "duplicate_of": None, "flag_note": "", "decided_by": "claude", "is_active": False}
        inactive += 1
    for f in finals.values():
        if f["is_business_like"] is None:
            f["is_business_like"] = True
            f["business_flag_reason"] = (f["business_flag_reason"] + "; flag missing -> true").strip("; ")

    cmap = []
    for r in mapping:
        cmap.append({
            "mapping_version": MAPPING_VERSION, "source": r["source"],
            "source_id": r["source_id"] if r["source"] == "google" else "",
            "source_category": r["source_category"], "source_display_name": r["source_display_name"],
            "source_level": r["source_level"], "source_path": r["source_path"],
            "legacy_overture_names": [x.strip() for x in r["legacy_overture_names"].split(";") if x.strip()],
            "final_id": r["final_id"], "source_is_business_like": tf(r["source_is_business_like"]),
            "match_type": r["match_type"], "matched_google_id": r["matched_google_id"],
            "confidence": r["confidence"], "reason": r["reason"], "decided_by": r["decided_by"] or "claude"})
    return [finals[k] for k in sorted(finals)], cmap, inactive


# =============================================================================================== overture
def read_parquet_rows():
    import duckdb
    if not os.path.exists(MASTER_PARQUET):
        stop(f"not found: {os.path.relpath(MASTER_PARQUET, ROOT)}")
    con = duckdb.connect()
    cur = con.execute("SELECT * FROM read_parquet(?)", [MASTER_PARQUET.replace("\\", "/")])
    names = [d[0] for d in cur.description]
    rows = [dict(zip(names, r)) for r in cur.fetchall()]
    tiles = [p.replace("\\", "/") for p in sorted(glob.glob(TILES_GLOB)) if ".partial." not in p]
    if not tiles:
        stop(f"no downloaded tile found ({os.path.relpath(TILES_GLOB, ROOT)})")
    cur = con.execute("""SELECT * EXCLUDE (geometry) FROM read_parquet(?, union_by_name=true)
                         QUALIFY row_number() OVER (PARTITION BY id ORDER BY version DESC NULLS LAST) = 1""", [tiles])
    names = [d[0] for d in cur.description]
    raw = {}
    want = {r["id"] for r in rows}
    for r in cur.fetchall():
        d = dict(zip(names, r))
        if d["id"] in want:
            raw[d["id"]] = clean_json(d)
    return rows, raw, tiles


STATUS = {"temporarily_closed": "Temporarily closed", "permanently_closed": "Permanently closed"}


def business_row(p):
    emails = [e for e in [p["email"]] + list(p["other_emails"] or []) if e]
    return {
        "source": "overture", "overture_id": p["id"], "name": p["name"] or "",
        "overture_category": p["category"] or "", "final_category_id": p["final_category_id"] or None,
        "is_business_like": p["is_business_like"],
        "phone": p["phone"] or "", "phone_e164": p["phone"] if re.fullmatch(r"\+[0-9]{6,15}", p["phone"] or "") else "",
        "other_phones": [x for x in (p["other_phones"] or []) if re.fullmatch(r"\+[0-9]{6,15}", x)],
        "email": p["email"] or "", "emails": emails,
        "website_url": p["website_home_url"] or "", "domain": (p["website_domain"] or "").lower(),
        "other_websites": list(p["other_websites"] or []),
        "address": p["address_freeform"] or "", "suburb": p["locality"] or "", "state": p["state"] or "",
        "postcode": p["postcode"] or "", "country": p["country"] or "AU",
        "latitude": p["lat"], "longitude": p["lng"],
        "business_status": STATUS.get(p["operating_status"] or "", ""),
        "details_status": "n/a", "enrich_status": "overture_only",
    }   # geog is NOT sent: the database fills it from latitude/longitude (generated column)


def source_record_row(p, raw, business_id):
    text = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    lic = p["real_source_license"] or ""
    return {"source": "overture", "source_id": p["id"], "release": RELEASE, "business_id": business_id,
            "raw": raw, "content_hash": hashlib.md5(text.encode("utf-8")).hexdigest(),
            "license_note": f"{lic} (real source: {p['real_source'] or 'unknown'}; via Overture Maps)".strip(),
            "fetched_at": p["collected_at"] or None}


def field_source_rows(p, business_id, record_id):
    out = []
    for field, value in (("phone", p["phone"]), ("website", p["website_home_url"]), ("email", p["email"])):
        if value:
            out.append({"business_id": business_id, "field": field, "value": value, "source": "overture",
                        "source_id": p["id"], "source_record_id": record_id, "is_current": True,
                        "note": f"real_source={p['real_source'] or 'unknown'}"})
    return out


SOCIAL = [("facebook.com", "facebook"), ("fb.com", "facebook"), ("instagram.com", "instagram"),
          ("linkedin.com", "linkedin"), ("twitter.com", "x"), ("x.com", "x"), ("youtube.com", "youtube"),
          ("youtu.be", "youtube"), ("tiktok.com", "tiktok"), ("pinterest.com", "pinterest"),
          ("pinterest.com.au", "pinterest"), ("threads.net", "threads")]


def social_row(url, business_id):
    """platform, kind, handle and canonical URL from a profile link. Nothing is fetched."""
    u = url.strip()
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    parts = urlsplit(u)
    host = (parts.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    host = host[2:] if host.startswith("m.") else host
    platform = next((p for d, p in SOCIAL if host == d or host.endswith("." + d)), "other")
    segs = [s for s in parts.path.split("/") if s]
    kind, handle = "page", ""
    if platform == "facebook" and segs[:1] == ["profile.php"]:
        handle = (parse_qs(parts.query).get("id") or [""])[0]
    elif platform == "linkedin" and len(segs) >= 2 and segs[0].lower() in ("company", "in", "school", "showcase"):
        kind = "person" if segs[0].lower() == "in" else "company"
        handle = segs[1]
    elif platform == "youtube" and segs and segs[0].lower() in ("channel", "user", "c") and len(segs) >= 2:
        handle = segs[1]
    elif segs:
        handle = segs[0]
    handle = handle.lstrip("@").lower()
    if platform == "other":
        handle = (host + "/" + "/".join(segs)).strip("/").lower()
    if not handle:
        return None
    canon = f"https://{'www.' if platform in ('facebook', 'instagram', 'linkedin') else ''}{host}{parts.path.rstrip('/')}"
    if parts.query and platform == "facebook" and segs[:1] == ["profile.php"]:
        canon += "?" + parts.query
    return {"business_id": business_id, "platform": platform, "kind": kind, "handle": handle, "url": canon,
            "source": "overture", "source_url": ""}


# =============================================================================================== checks
def check_rows(table, rows, schema, problems):
    cols = schema.get(table)
    if cols is None:
        problems.append(f"{table}: table not in the schema")
        return
    unknown = Counter(k for r in rows for k in r if k not in cols)
    for k, n in unknown.items():
        problems.append(f"{table}.{k}: column not in the schema ({n} rows)")
    for k in cols:
        if "generated always as (" in cols[k] and any(k in r for r in rows):
            problems.append(f"{table}.{k}: generated column must not be sent")


def value_checks(fc, cmap, biz, socials, schema_sql, setup_sql):
    issues = []
    fids = {f["final_id"] for f in fc}
    bad = [f["final_id"] for f in fc if not re.fullmatch(r"[GO][0-9]{4}", f["final_id"])]
    if bad: issues.append(f"final_categories: bad final_id format {bad[:5]}")
    bad = [f["final_id"] for f in fc if f["duplicate_of"] and f["duplicate_of"] not in fids]
    if bad: issues.append(f"final_categories: duplicate_of points to unknown id {bad[:5]}")
    bad = [c["source_category"] for c in cmap if c["final_id"] not in fids]
    if bad: issues.append(f"category_map: final_id not in final_categories {bad[:5]}")
    bad = [c for c in cmap if c["confidence"] not in ("", "high", "medium", "low", "user")]
    if bad: issues.append(f"category_map: confidence value not allowed ({len(bad)})")
    keys = Counter((c["mapping_version"], c["source"], c["source_category"], c["source_id"]) for c in cmap)
    dup = [k for k, n in keys.items() if n > 1]
    if dup: issues.append(f"category_map: duplicate unique keys {dup[:3]}")
    bad = [b["overture_id"] for b in biz if b["final_category_id"] and b["final_category_id"] not in fids]
    if bad: issues.append(f"businesses: final_category_id not in final_categories ({len(bad)})")
    allowed = allowed_values(setup_sql, "enrich_status") or allowed_values(schema_sql, "enrich_status")
    orig = allowed_values(schema_sql, "enrich_status")
    if allowed is not None and "overture_only" not in allowed:
        issues.append("businesses.enrich_status: 'overture_only' not allowed by the schema")
    bad = [b for b in biz if b["phone_e164"] and not re.fullmatch(r"\+[0-9]{6,15}", b["phone_e164"])]
    if bad: issues.append(f"businesses.phone_e164: bad format ({len(bad)})")
    bad = [b for b in biz if b["latitude"] is None or not -90 <= b["latitude"] <= 90]
    if bad: issues.append(f"businesses: latitude missing / out of range ({len(bad)})")
    dup = [k for k, n in Counter(b["overture_id"] for b in biz).items() if n > 1]
    if dup: issues.append(f"businesses: duplicate overture_id ({len(dup)})")
    plat = allowed_values(schema_sql, "platform")
    bad = [s for s in socials if plat and s["platform"] not in plat]
    if bad: issues.append(f"social_profiles: platform not allowed ({len(bad)})")
    notes = []
    if orig is not None and "overture_only" not in orig:
        notes.append("enrich_status 'overture_only' is allowed only after loader/loader_setup.sql")
    return issues, notes


# =============================================================================================== REST client
class Supa:
    def __init__(self, url, key):
        import requests
        self.r = requests
        self.base = url.rstrip("/") + "/rest/v1"
        # New secret keys (sb_secret_...) go ONLY in the "apikey" header: they are not JWTs, and Supabase's docs
        # say not to send them as "Authorization: Bearer" (supabase.com/docs/guides/api/api-keys).
        # A legacy service_role key (a JWT, starts with "eyJ") is also sent as Bearer, as Supabase expects for it.
        self.h = {"apikey": key, "Content-Type": "application/json",
                  "User-Agent": "scrping-loader/1.0 (python-requests; server-side script)"}
        if key.startswith("eyJ"):
            self.h["Authorization"] = "Bearer " + key
        self.key_type = "secret key (sb_secret_)" if key.startswith("sb_secret_") else (
            "legacy service_role JWT" if key.startswith("eyJ") else "unknown key type")

    def call(self, method, path, what, body=None, params=None, prefer=None):
        headers = dict(self.h)
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        for attempt in range(1, RETRIES + 2):
            try:
                resp = self.r.request(method, self.base + path, headers=headers, params=params, data=data, timeout=120)
            except (self.r.ConnectionError, self.r.Timeout) as e:
                err = f"{type(e).__name__}: {e}"
                if attempt <= RETRIES:
                    say(f"   temporary network error ({redact(err)[:150]}); retry {attempt}/{RETRIES}")
                    time.sleep(3 * attempt)
                    continue
                stop(f"{what}: network error after {RETRIES} retries: {err}")
            if resp.status_code in TEMPORARY_HTTP and attempt <= RETRIES:
                say(f"   temporary HTTP {resp.status_code}; retry {attempt}/{RETRIES}")
                time.sleep(3 * attempt)
                continue
            if resp.status_code >= 400:
                stop(f"{what}: HTTP {resp.status_code}\n{resp.text}")
            return resp
        stop(f"{what}: gave up")

    def upsert(self, table, rows, on_conflict, what):
        self.call("POST", f"/{table}", what, body=rows, params={"on_conflict": on_conflict},
                  prefer="resolution=merge-duplicates,return=minimal")

    def rpc(self, fn, what, body):
        return self.call("POST", f"/rpc/{fn}", what, body=body).json()

    def count(self, table, filters=None):
        params = {"select": "*"}
        params.update(filters or {})
        resp = self.call("HEAD", f"/{table}", f"count {table}", params=params, prefer="count=exact")
        rng = resp.headers.get("Content-Range", "")
        return int(rng.split("/")[-1]) if "/" in rng and rng.split("/")[-1].isdigit() else None

    def id_map(self, table, key_col, filters):
        out, offset, page = {}, 0, 1000
        while True:
            params = {"select": f"id,{key_col}", "order": "id", "limit": page, "offset": offset}
            params.update(filters)
            rows = self.call("GET", f"/{table}", f"read ids from {table}", params=params).json()
            for r in rows:
                out[r[key_col]] = r["id"]
            if len(rows) < page:
                return out
            offset += page


def test_read():
    """READ-ONLY: counts rows (HTTP HEAD requests). Writes nothing."""
    say("MODE: TEST-READ (read-only, writes nothing)")
    url, key = read_env()
    db = Supa(url, key)
    say(f"key from loader/.env: {db.key_type} (value not shown); sent in the 'apikey' header"
        + (" and as Bearer" if "Authorization" in db.h else " only"))
    for t in ("final_categories", "category_map", "businesses", "source_records", "field_sources", "social_profiles"):
        say(f"   {t:18} rows: {db.count(t)}")
    say("TEST-READ OK: connection and key work (nothing was written).")


def read_env():
    if not os.path.exists(ENV_FILE):
        stop(f"loader/.env not found. Copy loader/.env.example to loader/.env and fill in the two values.")
    vals = {}
    with open(ENV_FILE, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    url, key = vals.get("SUPABASE_URL", ""), vals.get("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        stop("loader/.env must have both SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY filled in")
    if not url.startswith("https://"):
        stop("SUPABASE_URL in loader/.env must start with https://")
    _SECRET.append(key)
    return url, key


# =============================================================================================== main
def show(table, rows, total=None):
    say("")
    say(f"--- {table}: {total if total is not None else len(rows):,} rows; sample (first 5):")
    for r in rows[:5]:
        d = {}
        for k, v in r.items():
            if k == "raw":
                v = json.dumps(v, ensure_ascii=False)[:160] + " ..."
            elif isinstance(v, str) and len(v) > 60:
                v = v[:57] + "..."
            d[k] = v
        say("   " + json.dumps(d, ensure_ascii=False, default=str))


def size_mb(rows):
    return len(json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8")) / 1e6


def main():
    ap = argparse.ArgumentParser(description="Load categories and Overture ACT businesses into Supabase.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="(default) check and show, write nothing")
    g.add_argument("--apply", action="store_true", help="really write to Supabase")
    g.add_argument("--test-read", action="store_true", help="read-only connection test: count rows, write nothing")
    a = ap.parse_args()
    apply = a.apply
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if a.test_read:
        test_read()
        return
    say(f"MODE: {'APPLY (writes to Supabase)' if apply else 'DRY RUN (writes nothing, no connection)'}")

    schema, added = parse_schema()
    schema_sql = open(SCHEMA_SQL, encoding="utf-8").read()
    setup_sql = open(SETUP_SQL, encoding="utf-8").read() if os.path.exists(SETUP_SQL) else ""
    say(f"schema: {os.path.relpath(SCHEMA_SQL, ROOT)} ({len(schema)} tables)"
        + (f" + loader_setup.sql adds {', '.join(added)}" if added else ""))

    fc, cmap, inactive = build_categories()
    parquet_rows, raw, tiles = read_parquet_rows()
    say(f"parquet: {os.path.relpath(MASTER_PARQUET, ROOT)} -> {len(parquet_rows):,} rows; raw rows from "
        f"{len(tiles)} tile(s): {len(raw):,}")
    if len(raw) != len(parquet_rows):
        stop(f"raw rows found for {len(raw)} of {len(parquet_rows)} businesses")

    biz = [business_row(p) for p in parquet_rows]
    # previews with placeholder ids (real ids come from the database during --apply)
    srec = [source_record_row(p, raw[p["id"]], "<businesses.id>") for p in parquet_rows]
    fsrc = [r for p in parquet_rows for r in field_source_rows(p, "<businesses.id>", "<source_records.id>")]
    soc, soc_skipped = [], 0
    for p in parquet_rows:
        seen = set()
        for u in p["socials"] or []:
            s = social_row(u, "<businesses.id>")
            if s is None:
                soc_skipped += 1
            elif (s["platform"], s["handle"]) not in seen:
                seen.add((s["platform"], s["handle"]))
                soc.append(dict(s, _oid=p["id"]))

    problems = []
    check_rows("final_categories", fc, schema, problems)
    check_rows("category_map", cmap, schema, problems)
    check_rows("businesses", biz, schema, problems)
    check_rows("source_records", srec, schema, problems)
    check_rows("field_sources", fsrc, schema, problems)
    check_rows("social_profiles", [{k: v for k, v in s.items() if k != "_oid"} for s in soc], schema, problems)
    issues, notes = value_checks(fc, cmap, biz, soc, schema_sql, setup_sql)
    problems += issues

    show("final_categories", fc)
    say(f"   (active {len(fc) - inactive:,}; inactive = reserved IDs not used by mapping 4: {inactive:,})")
    show("category_map", cmap)
    say(f"   (mapping_version = '{MAPPING_VERSION}')")
    show("businesses", biz)
    bl = Counter(b["is_business_like"] for b in biz)
    say(f"   (is_business_like true / false / null: {bl[True]:,} / {bl[False]:,} / {bl[None]:,}; "
        f"with phone {sum(1 for b in biz if b['phone']):,}, website {sum(1 for b in biz if b['website_url']):,}, "
        f"email {sum(1 for b in biz if b['email']):,})")
    show("source_records", srec)
    show("field_sources", fsrc)
    fcount = Counter(r["field"] for r in fsrc)
    say(f"   (phone {fcount['phone']:,}, website {fcount['website']:,}, email {fcount['email']:,})")
    show("social_profiles", [{k: v for k, v in s.items() if k != "_oid"} for s in soc])
    say(f"   (by platform: {dict(Counter(s['platform'] for s in soc).most_common())}; "
        f"LinkedIn = URL only, never fetched; links without a handle skipped: {soc_skipped})")

    say("")
    say("Rough payload size (JSON; the database with indexes will be larger, roughly 2-3x):")
    for name, rows in (("final_categories", fc), ("category_map", cmap), ("businesses", biz),
                       ("source_records", srec), ("field_sources", fsrc), ("social_profiles", soc)):
        say(f"   {name:18} {size_mb(rows):7.1f} MB")
    say("")
    say("SCHEMA CHECK: " + ("OK - every column exists and the values pass the checks" if not problems
                            else f"{len(problems)} problem(s)"))
    for p in problems:
        say("   - " + p)
    for n in notes:
        say("   note: " + n)

    if not apply:
        say("")
        say("DRY RUN finished: nothing was written and no connection was made.")
        return
    if problems:
        stop("fix the schema problems above first")

    # ------------------------------------------------------------------------------------- APPLY
    url, key = read_env()
    db = Supa(url, key)
    say(f"connecting to Supabase (key from loader/.env, not shown) ...")
    try:
        size0 = db.rpc("loader_db_size_mb", "check loader functions", {})
    except SystemExit:
        say("Hint: run docs/supabase_schema.sql and then loader/loader_setup.sql in the Supabase SQL editor first.")
        raise
    say(f"database size before: {size0} MB")

    def run_batches(label, rows, fn):
        n = math.ceil(len(rows) / BATCH)
        t0 = time.time()
        for i, part in chunks(rows):
            fn(part, f"{label} batch {i}/{n}")
            say(f"   {label}: batch {i}/{n} ({min(i * BATCH, len(rows)):,}/{len(rows):,}) {time.time() - t0:.0f}s")

    say("\n[1/6] final_categories")
    first = [dict(f, duplicate_of=None) for f in fc]       # pass 1 without duplicate_of (targets may come later)
    run_batches("final_categories", first, lambda part, w: db.upsert("final_categories", part, "final_id", w))
    dups = [f for f in fc if f["duplicate_of"]]
    run_batches("final_categories duplicate_of", dups, lambda part, w: db.upsert("final_categories", part, "final_id", w))

    say("\n[2/6] category_map")
    run_batches("category_map", cmap, lambda part, w: db.upsert(
        "category_map", part, "mapping_version,source,source_category,source_id", w))

    say("\n[3/6] businesses")
    run_batches("businesses", biz, lambda part, w: db.rpc("loader_upsert_businesses", w, {"rows": part}))
    bid = db.id_map("businesses", "overture_id", {"overture_id": "not.is.null", "merged_into_id": "is.null"})
    missing = [p["id"] for p in parquet_rows if p["id"] not in bid]
    if missing:
        stop(f"{len(missing)} businesses not found after loading, e.g. {missing[:3]}")

    say("\n[4/6] source_records")
    srec = [source_record_row(p, raw[p["id"]], bid[p["id"]]) for p in parquet_rows]
    run_batches("source_records", srec, lambda part, w: db.upsert("source_records", part, "source,source_id,release", w))
    rid = db.id_map("source_records", "source_id", {"source": "eq.overture", "release": f"eq.{RELEASE}"})

    say("\n[5/6] field_sources")
    fsrc = [r for p in parquet_rows for r in field_source_rows(p, bid[p["id"]], rid.get(p["id"]))]
    run_batches("field_sources", fsrc, lambda part, w: db.rpc("loader_upsert_field_sources", w, {"rows": part}))

    say("\n[6/6] social_profiles")
    socr = [dict({k: v for k, v in s.items() if k != "_oid"}, business_id=bid[s["_oid"]]) for s in soc]
    run_batches("social_profiles", socr, lambda part, w: db.rpc("loader_upsert_social_profiles", w, {"rows": part}))

    # ------------------------------------------------------------------------------------- verify
    say("\nVERIFY (database vs files)")
    checks = [
        ("final_categories", db.count("final_categories"), len(fc)),
        (f"category_map ({MAPPING_VERSION})", db.count("category_map", {"mapping_version": f"eq.{MAPPING_VERSION}"}), len(cmap)),
        ("businesses source=overture", db.count("businesses", {"source": "eq.overture"}), len(biz)),
        ("  is_business_like = true", db.count("businesses", {"source": "eq.overture", "is_business_like": "is.true"}), bl[True]),
        ("  is_business_like = false", db.count("businesses", {"source": "eq.overture", "is_business_like": "is.false"}), bl[False]),
        ("  is_business_like = null", db.count("businesses", {"source": "eq.overture", "is_business_like": "is.null"}), bl[None]),
        (f"source_records overture {RELEASE}", db.count("source_records", {"source": "eq.overture", "release": f"eq.{RELEASE}"}), len(srec)),
        ("field_sources source=overture", db.count("field_sources", {"source": "eq.overture"}), len(fsrc)),
        ("social_profiles source=overture", db.count("social_profiles", {"source": "eq.overture"}), len(socr)),
    ]
    ok = True
    for name, got, want in checks:
        same = got == want
        ok &= same
        say(f"   {name:36} database {got if got is not None else '?':>8}   files {want:>8}   {'OK' if same else 'DIFFERENT'}")
    for s in ("google", "both"):
        say(f"   businesses source={s:<26} database {db.count('businesses', {'source': f'eq.{s}'})}")
    size1 = db.rpc("loader_db_size_mb", "database size", {})
    say(f"\ndatabase size: {size1} MB of the Free plan's 500 MB ({100 * float(size1) / 500:.0f}%)")
    say("ALL COUNTS MATCH" if ok else "SOME COUNTS DIFFER - see above")


if __name__ == "__main__":
    main()
