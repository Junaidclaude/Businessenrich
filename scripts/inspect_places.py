"""
inspect_places.py  -  Overture se download hui LOCAL parquet file ko check karti hai.

Pehle file download karo (CMD me, ek hi line):
    pip install overturemaps
    overturemaps download --bbox=149.05,-35.35,149.20,-35.20 -f geoparquet --type=place -o places_canberra.parquet

Phir:
    pip install duckdb
    python inspect_places.py places_canberra.parquet

Ye script:
  1. Columns ke naam + type dikhati hai
  2. Total records ginti hai
  3. Har column me kitne records me value bhari hai (website/phone/email waghera)
  4. 3 sample records dikhati hai
  5. Sab 'inspect_output.txt' me save karti hai (ye file paste kar do)

Ye sirf LOCAL file padhti hai. Internet ya DuckDB extensions ki zaroorat nahi.
(bbox ke numbers approximate Canberra ke hain: west,south,east,north. Mene ye apni taraf se run nahi kiya.)
"""

import os
import sys

try:
    import duckdb
except ImportError:
    print("duckdb install nahi hai. Pehle ye chalao:  pip install duckdb")
    sys.exit(1)

# Project folder = the folder above scripts/ (folder layout: docs/MOVES.md).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data", "overture", "places_canberra.parquet")
if not os.path.exists(FILE):  # not found from the current folder -> look from the project folder
    FILE = os.path.join(ROOT, FILE)
FILE = FILE.replace("\\", "/")
OUT_FILE = os.path.join(ROOT, "data", "reports", "inspect_output.txt")
lines = []


def log(text=""):
    print(text)
    lines.append(str(text))


def q(name):
    """Column name ko quote karo (special characters ke liye)."""
    return '"' + name.replace('"', '""') + '"'


def main():
    path = FILE.replace("\\", "/")
    log(f"File: {FILE}")
    con = duckdb.connect()

    # ---- 1. schema ----
    try:
        schema = con.execute(
            f"DESCRIBE SELECT * FROM read_parquet('{path}')"
        ).fetchall()
    except Exception as e:
        log(f"[error] File nahi padh paya: {e}")
        save()
        return

    log()
    log("=== COLUMNS (name, type) ===")
    for r in schema:
        log(f"{r[0]}    {r[1]}")

    # ---- 2. total ----
    total = con.execute(f"SELECT count(*) FROM read_parquet('{path}')").fetchone()[0]
    log()
    log(f"=== TOTAL RECORDS: {total} ===")
    if total == 0:
        log("File me 0 records hain. bbox ya type check karo.")
        save()
        return

    # ---- 3. kitne records me value bhari hai ----
    log()
    log("=== HAR COLUMN ME KITNE RECORDS ME VALUE HAI ===")
    log("(list wale columns me 'khaali list' ko value nahi gina gaya)")
    for name, ctype, *_ in schema:
        col = q(name)
        try:
            if str(ctype).endswith("[]"):
                n = con.execute(
                    f"SELECT count(*) FROM read_parquet('{path}') "
                    f"WHERE {col} IS NOT NULL AND len({col}) > 0"
                ).fetchone()[0]
            else:
                n = con.execute(
                    f"SELECT count({col}) FROM read_parquet('{path}')"
                ).fetchone()[0]
            pct = 100.0 * n / total
            log(f"{name}: {n} / {total}  ({pct:.1f}%)")
        except Exception as e:
            log(f"{name}: gin nahi paya ({e})")

    # ---- 4. samples ----
    log()
    log("=== 3 SAMPLE RECORDS ===")
    cols_wanted = [r[0] for r in schema if r[0] != "geometry"]
    select_list = ", ".join(q(c) for c in cols_wanted)
    try:
        cur = con.execute(
            f"SELECT {select_list} FROM read_parquet('{path}') LIMIT 3"
        )
        names = [d[0] for d in cur.description]
        for i, row in enumerate(cur.fetchall(), start=1):
            log(f"--- record {i} ---")
            for n, v in zip(names, row):
                log(f"{n}: {v}")
    except Exception as e:
        log(f"[error] Sample nahi mile: {e}")

    save()


def save():
    try:
        with open(OUT_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print(f"\nSaved: {OUT_FILE}  (is file ka content paste kar do)")
    except Exception as e:
        print(f"File save nahi hui: {e}")


if __name__ == "__main__":
    main()
