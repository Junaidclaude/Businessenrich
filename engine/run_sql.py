"""
run_sql.py - run ONE SQL file from engine/sql/ against the Supabase database, safely.

    python engine/run_sql.py engine/sql/engine_keywords_1.sql            # SHOW only: SQL summary + safety scan
    python engine/run_sql.py engine/sql/engine_keywords_1.sql --apply    # run it (one transaction)

Rules built in:
  * connection string ONLY from engine/.env (SUPABASE_DB_URL); never printed (blanked in every error text)
  * blocked unless --allow-destructive: DROP TABLE / SCHEMA / COLUMN / VIEW ... CASCADE, TRUNCATE, DELETE,
    ALTER COLUMN ... TYPE  (other DROPs, e.g. drop constraint / policy / function before re-creating, are listed)
  * the whole file runs in ONE transaction: an error = nothing changes
  * database size before / after; refused if the database is already above the 400 MB limit
  * every run is logged in engine/state/sql_runs.log (time, file, md5, result)
"""

import argparse
import datetime as dt
import hashlib
import os
import re
import sys

import common as C

BLOCK = [
    (r"\bdrop\s+table\b", "DROP TABLE"),
    (r"\bdrop\s+schema\b", "DROP SCHEMA"),
    (r"\bdrop\s+column\b", "DROP COLUMN"),
    (r"\bcascade\s*;", "... CASCADE"),
    (r"(?:^|;)\s*truncate\b", "TRUNCATE"),
    (r"\bdelete\s+from\b", "DELETE"),
    (r"\balter\s+column\s+\w+\s+(set\s+data\s+)?type\b", "ALTER COLUMN TYPE"),
]
LIST = [(r"\bdrop\s+(constraint|policy|function|view|trigger|index)\b", "DROP (re-created in the same file)")]


def db_url():
    vals = {}
    with open(C.ENV_FILE, encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    url = vals.get("SUPABASE_DB_URL", "")
    if not url.startswith(("postgresql://", "postgres://")):
        C.stop("engine/.env has no SUPABASE_DB_URL (Supabase -> Connect -> Session pooler -> URI)")
    C.L._SECRET.append(url)
    m = re.match(r"postgres(?:ql)?://[^:]+:([^@]+)@", url)
    if m:
        C.L._SECRET.append(m.group(1))      # the password alone, too
    return url


def rel(path):
    try:
        return os.path.relpath(path, C.ROOT)
    except ValueError:
        return path


def strip_comments(sql):
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return re.sub(r"--[^\n]*", " ", sql)


def connect():
    import psycopg
    try:
        return psycopg.connect(db_url(), autocommit=True, prepare_threshold=None, connect_timeout=20,
                               cursor_factory=psycopg.ClientCursor)
    except Exception as e:  # noqa: BLE001
        C.stop(f"could not connect to the database: {type(e).__name__}: {e}")


def size_mb(conn):
    return float(conn.execute("select round(pg_database_size(current_database()) / 1024.0 / 1024.0, 1)").fetchone()[0])


def log(line):
    os.makedirs(C.STATE_DIR, exist_ok=True)
    with open(os.path.join(C.STATE_DIR, "sql_runs.log"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_file(path, apply=False, allow_destructive=False, say=C.say):
    with open(path, encoding="utf-8") as fh:
        sql = fh.read()
    md5 = hashlib.md5(sql.encode("utf-8")).hexdigest()
    body = strip_comments(sql).lower()
    blocked = [name for pat, name in BLOCK if re.search(pat, body)]
    listed = sorted({m.group(0) for pat, _ in LIST for m in re.finditer(pat, body)})
    say(f"file: {rel(path)}  ({len(sql.splitlines())} lines, md5 {md5[:10]})")
    stmts = Counter_statements(body)
    say(f"statements: {stmts}")
    if listed:
        say(f"drops that are re-created in the file: {listed}")
    if blocked and not allow_destructive:
        C.stop(f"BLOCKED: the file contains {blocked}. Not run. (Needs your explicit OK and --allow-destructive.)")
    if not apply:
        say("SHOW only: nothing was run. Add --apply to run it.")
        return
    conn = connect()
    before = size_mb(conn)
    if before >= C.SIZE_LIMIT_MB:
        C.stop(f"database is {before} MB (limit {C.SIZE_LIMIT_MB} MB): not run")
    wrapped = sql if re.match(r"\s*begin\s*;", body) else "begin;\n" + sql + "\ncommit;\n"
    t0 = dt.datetime.now()
    try:
        conn.execute(wrapped)
    except Exception as e:  # noqa: BLE001
        try:
            conn.execute("rollback")
        except Exception:  # noqa: BLE001
            pass
        log(f"{t0:%Y-%m-%d %H:%M:%S}  FAILED  {rel(path)}  md5 {md5}  {C.L.redact(str(e))[:300]}")
        C.stop(f"SQL failed, the transaction was rolled back (nothing changed):\n{type(e).__name__}: {e}")
    after = size_mb(conn)
    conn.close()
    log(f"{t0:%Y-%m-%d %H:%M:%S}  OK      {rel(path)}  md5 {md5}  size {before} -> {after} MB")
    say(f"OK: ran in one transaction. Database size {before} MB -> {after} MB (limit {C.SIZE_LIMIT_MB} MB)")


def Counter_statements(body):
    from collections import Counter
    c = Counter()
    for m in re.finditer(r"\b(create\s+or\s+replace\s+(?:function|view)|create\s+(?:table|index|unique\s+index|policy|"
                         r"view|function|trigger)|alter\s+table|grant|revoke|insert\s+into|update)\b", body):
        c[re.sub(r"\s+", " ", m.group(1))] += 1
    return dict(c)


def main():
    ap = argparse.ArgumentParser(description="run one SQL file safely (show first, --apply to run)")
    ap.add_argument("file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--allow-destructive", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    path = a.file if os.path.isabs(a.file) else os.path.join(C.ROOT, a.file)
    if not os.path.exists(path):
        path = os.path.join(os.getcwd(), a.file)
    if not os.path.exists(path):
        C.stop(f"file not found: {a.file}")
    run_file(path, a.apply, a.allow_destructive)


if __name__ == "__main__":
    sys.exit(main())
