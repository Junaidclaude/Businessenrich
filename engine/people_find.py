"""Admin > People finder: runs the people searches made on the admin page (people_find_jobs, engine/sql/people_find_1.sql).

    python people_find.py --check                     which sources are ready (API keys in engine/.env) + the queue
    python people_find.py --serve [--for 50]          server (cron, every minute): website + register searches
    python people_find.py --linkedin                  PC: Chrome opens, you sign in to LinkedIn, then the queued
                                                      LinkedIn searches run (Ctrl+C stops; the job goes on next time)
    python people_find.py --linkedin --excel IN.xlsx [--out OUT.xlsx]
                                                      your script's Excel mode: column A = site, B = LinkedIn URL ->
                                                      one row per person found (website + LinkedIn); no database
    python people_find.py --try SOURCE COMPANY_ID     what one company gives (nothing is saved)
    python people_find.py --probe register_nz COMPANY_ID   the register's raw answer (to check its field names)

People are saved in public.people (same company + same person = the row is completed, not doubled: people_names
.same_person). Each source is a module in engine/people_sources/ (see its __init__ for how to add one).
"""
import argparse
import json
import os
import random
import socket
import sys
import time

import common as C
import people_names as PN
import run_sql
from people_sources import SOURCES, Stop, load

SAVE_SOURCE = {"website": "website_crawl", "linkedin": "linkedin", "register_nz": "register_nz",
               "register_au_abn": "register_au_abn", "register_uk": "register_uk"}
UK = {"UK", "GB"}
ME = f"{socket.gethostname()}:{os.getpid()}"


def say(text):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), text, flush=True)


def env_keys():
    """the API keys the sources need, from engine/.env (only those names are read; values are never printed)"""
    names = {k for s in SOURCES for k in load_quiet(s, "NEEDS", [])} | {"NZBN_API_BASE"}
    vals = {}
    if os.path.exists(C.ENV_FILE):
        with open(C.ENV_FILE, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() in names:
                        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def load_quiet(key, attr, default):
    try:
        return getattr(load(key), attr, default)
    except Exception:  # noqa: BLE001 - a source that cannot load (no selenium on the server) needs nothing here
        return default


# --- the database --------------------------------------------------------------------------------------------------

def company_row(db, business_id):
    r = db.execute("""select id, name, coalesce(website_url, ''), coalesce(domain, ''), coalesce(country, ''),
                             coalesce(state, ''), coalesce(postcode, ''), coalesce(suburb, ''), coalesce(abn, ''),
                             coalesce(to_jsonb(b) -> 'register_ids', '{}'::jsonb)
                        from businesses b where id = %s""", (business_id,)).fetchone()
    if not r:
        return None
    keys = ["id", "name", "website_url", "domain", "country", "state", "postcode", "suburb", "abn", "register_ids"]
    c = dict(zip(keys, r))
    c["linkedin_urls"] = [u for (u,) in db.execute(
        """select url from social_profiles where business_id = %s and platform = 'linkedin' and kind = 'company'
            order by id""", (business_id,)).fetchall()]
    return c


def country_ok(module, company):
    want = getattr(module, "COUNTRY", "")
    have = (company.get("country") or "").upper()
    return not want or have == want or (want in UK and have in UK)


def save_people(db, company_id, job_id, source, people):
    """-> (people the source showed that are persons, of them new rows)"""
    rows = db.execute("select id, name from people where business_id = %s", (company_id,)).fetchall()
    found = added = 0
    for p in people:
        parsed = PN.parse(p["name"], p.get("title") or "unknown", p.get("role_text") or "")
        if not parsed["is_person"]:
            continue
        found += 1
        same = next((r for r in rows if PN.same_person(r[1], p["name"])), None)
        if same:
            db.execute("""update people set title = case when coalesce(title, '') = '' then %s else title end,
                                 linkedin_url = case when coalesce(linkedin_url, '') = '' then %s else linkedin_url end,
                                 last_seen_at = now()
                           where id = %s""", (parsed["title"], p.get("linkedin_url", ""), same[0]))
            continue
        r = db.execute(
            """insert into people (business_id, name, role, role_text, evidence_url, source, confidence, linkedin_url,
                                   found_at, last_seen_at, prefix, first_name, last_name, title, seniority, is_person,
                                   not_person_reason, name_parsed_at, source_job_id)
               values (%s, %s, %s, %s, %s, %s, %s, %s, now(), now(), %s, %s, %s, %s, %s, true, '', now(), %s)
               on conflict do nothing returning id""",
            (company_id, p["name"], p.get("title") or "unknown", p.get("role_text", ""), p.get("evidence_url", ""),
             SAVE_SOURCE[source], p.get("confidence", "medium"), p.get("linkedin_url", ""), parsed["prefix"],
             parsed["first_name"], parsed["last_name"], parsed["title"], parsed["seniority"], job_id)).fetchone()
        if r:
            added += 1
            rows.append((r[0], p["name"]))
    return found, added


def apply_company(db, company, upd):
    """what the source learnt about the company: its register ids, ABN, LinkedIn page"""
    if upd.get("register_ids"):
        db.execute("update businesses set register_ids = coalesce(register_ids, '{}'::jsonb) || %s::jsonb where id = %s",
                   (json.dumps(upd["register_ids"]), company["id"]))
    if upd.get("abn"):
        db.execute("update businesses set abn = %s where id = %s and coalesce(abn, '') = ''", (upd["abn"], company["id"]))
    url = upd.get("linkedin_url", "")
    if url:
        handle = url.rstrip("/").rsplit("/", 1)[-1].lower()
        db.execute("""insert into social_profiles (business_id, platform, kind, handle, url, source, source_url, found_at,
                                                   seen_at)
                      select %s, 'linkedin', 'company', %s, %s, 'website_crawl', %s, now(), now()
                       where not exists (select 1 from social_profiles where business_id = %s and platform = 'linkedin'
                                            and handle = %s)""",
                   (company["id"], handle, url, upd.get("linkedin_source_url", ""), company["id"], handle))


def claim(db, sources):
    return db.execute(
        """update people_find_jobs set status = 'running', claimed_by = %s, heartbeat_at = now(),
                  started_at = coalesce(started_at, now())
            where id = (select id from people_find_jobs
                         where source = any(%s) and not stop_requested
                           and (status = 'queued' or (status = 'running'
                                and (claimed_by = %s or heartbeat_at < now() - interval '5 minutes')))
                         order by id limit 1 for update skip locked)
        returning id, source, country""", (ME, list(sources), ME)).fetchone()


def finish(db, job_id, status, text=""):
    db.execute("""update people_find_jobs set status = %s, finished_at = now(), heartbeat_at = now(),
                         progress_text = case when %s <> '' then %s else progress_text end,
                         error = case when %s = 'failed' then %s else error end
                   where id = %s""", (status, text, text, status, text, job_id))


def release(db, job_id, text):
    """hand the job back (it goes on at the next run)"""
    db.execute("""update people_find_jobs set status = 'queued', claimed_by = '', progress_text = %s
                   where id = %s and status = 'running'""", (text[:300], job_id))


def run_job(db, job, ctx, deadline, pause=(0, 0)):
    """works through the job's companies until done / stopped / out of time. Stop goes up to the caller."""
    job_id, source, _ = job
    module = load(source)
    missing = [k for k in module.NEEDS if not ctx["env"].get(k)]
    if missing:
        finish(db, job_id, "failed", f"add {', '.join(missing)} to engine/.env (see engine/people_sources/{source}.py)")
        say(f"job {job_id}: {source} needs {', '.join(missing)} in engine/.env")
        return
    while True:
        if time.time() > deadline:
            return
        stop = db.execute("select stop_requested from people_find_jobs where id = %s", (job_id,)).fetchone()
        if not stop or stop[0]:
            finish(db, job_id, "stopped", "stopped from the admin page")
            return
        item = db.execute("""select id, business_id from people_find_items where job_id = %s and status = 'pending'
                              order by pos limit 1""", (job_id,)).fetchone()
        if not item:
            finish(db, job_id, "done")
            say(f"job {job_id}: done")
            return
        company = company_row(db, item[1])
        found = added = 0
        if not company:
            res = {"status": "skipped", "detail": "company not found", "people": [], "company": {}}
        elif not country_ok(module, company):
            res = {"status": "skipped", "detail": f"not a {module.COUNTRY} company ({company['country'] or '?'})",
                   "people": [], "company": {}}
        else:
            try:
                res = module.find(company, ctx)
            except Stop:
                raise
            except Exception as e:  # noqa: BLE001 - one company failing must not end the job
                res = {"status": "failed", "detail": f"{type(e).__name__}: {e}"[:300], "people": [], "company": {}}
            if res["people"]:
                found, added = save_people(db, company["id"], job_id, source, res["people"])
            if res["company"]:
                apply_company(db, company, res["company"])
        db.execute("""update people_find_items set status = %s, found = %s, added = %s, detail = %s, done_at = now()
                       where id = %s""", (res["status"], found, added, res["detail"][:300], item[0]))
        db.execute("""update people_find_jobs set done = done + %s, failed = failed + %s, people_found = people_found + %s,
                             people_added = people_added + %s, heartbeat_at = now(), progress_text = %s
                       where id = %s""",
                   (1 if res["status"] != "failed" else 0, 1 if res["status"] == "failed" else 0, found, added,
                    f"{(company or {}).get('name', '?')}: {res['detail']}"[:300], job_id))
        say(f"job {job_id} [{source}] {(company or {}).get('name', item[1])}: {res['status']}, {found} people "
            f"({added} new) - {res['detail']}")
        if pause[1]:
            time.sleep(random.uniform(*pause))


SERVER_SOURCES = [s for s in SOURCES if load_quiet(s, "RUNS_ON", "") == "server"]


def serve(for_seconds):
    db = run_sql.connect()
    ctx = {"env": env_keys()}
    deadline = time.time() + (for_seconds or 10 ** 9)
    while time.time() < deadline:
        job = claim(db, SERVER_SOURCES)
        if not job:
            return
        try:
            run_job(db, job, ctx, deadline)
        except Stop as e:
            if e.fatal:
                finish(db, job[0], "failed", str(e))
            else:
                release(db, job[0], str(e))
            say(f"job {job[0]}: {e}")
            return
        if time.time() < deadline:
            continue
        release(db, job[0], "goes on at the next run")


# --- LinkedIn on the PC -------------------------------------------------------------------------------------------------

def open_chrome():
    from selenium import webdriver
    opts = webdriver.ChromeOptions()
    opts.add_argument(f"--user-data-dir={os.path.join(C.STATE_DIR, 'linkedin_chrome')}")   # login kept here
    opts.add_argument("--start-maximized")
    opts.add_argument("--disable-notifications")
    driver = webdriver.Chrome(options=opts)
    driver.get("https://www.linkedin.com/feed/")
    input("\nChrome is open. Sign in to LinkedIn there if it asks (your password stays in Chrome), "
          "then come back here and press ENTER to start: ")
    return driver


def linkedin_queue():
    db = run_sql.connect()
    driver = open_chrome()
    ctx = {"env": env_keys(), "driver": driver}
    try:
        while True:
            job = claim(db, ["linkedin"])
            if not job:
                say("no LinkedIn search waiting (start one on Admin > People finder)")
                return
            try:
                run_job(db, job, ctx, time.time() + 10 ** 9, pause=(5, 10))
            except Stop as e:
                release(db, job[0], str(e))
                say(f"STOPPED: {e}")
                return
            except KeyboardInterrupt:
                release(db, job[0], "stopped on the PC (Ctrl+C): goes on at the next LinkedIn run")
                say("stopped (Ctrl+C)")
                return
    finally:
        driver.quit()


def linkedin_excel(path, out):
    """your script's Excel mode: A = site, B = LinkedIn URL -> one row per person (website + LinkedIn)"""
    import openpyxl
    from people_sources import linkedin, website
    wb = openpyxl.load_workbook(path, read_only=True)
    rows = [r for r in wb.active.iter_rows(min_row=2, values_only=True) if r and (r[0] or (len(r) > 1 and r[1]))]
    say(f"{len(rows)} companies in {path}")
    driver = open_chrome()
    ctx = {"env": {}, "driver": driver}
    out_rows = []
    try:
        for n, r in enumerate(rows, 1):
            site = str(r[0] or "").strip()
            li = str(r[1] or "").strip() if len(r) > 1 else ""
            company = {"id": 0, "name": "", "website_url": site, "linkedin_urls": [li] if li else []}
            for src, mod in (("website", website), ("linkedin", linkedin)):
                try:
                    res = mod.find(company, ctx)
                except Stop as e:
                    say(f"STOPPED: {e}")
                    raise
                except Exception as e:  # noqa: BLE001
                    res = {"status": "failed", "detail": f"{type(e).__name__}: {e}"[:200], "people": [], "company": {}}
                if src == "website" and res["company"].get("linkedin_url") and not li:
                    company["linkedin_urls"] = [res["company"]["linkedin_url"]]
                good = [p for p in res["people"] if PN.parse(p["name"], p["title"] or "unknown")["is_person"]]
                for p in good:
                    parsed = PN.parse(p["name"], p["title"] or "unknown", p.get("role_text", ""))
                    out_rows.append([site, li, src, p["name"], parsed["title"], parsed["seniority"], p["linkedin_url"],
                                     p["evidence_url"], res["detail"]])
                if not good:
                    out_rows.append([site, li, src, "", "", "", "", "", f"{res['status']}: {res['detail']}"])
                say(f"[{n}/{len(rows)}] {site or li} {src}: {len(good)} people - {res['detail']}")
            if n < len(rows):
                time.sleep(random.uniform(5, 10))
    finally:
        driver.quit()
        wbo = openpyxl.Workbook()
        ws = wbo.active
        ws.append(["Site", "LinkedIn URL", "Found on", "Name", "Title", "Seniority", "LinkedIn profile", "Page",
                   "Status"])
        for row in out_rows:
            ws.append(row)
        wbo.save(out)
        say(f"saved {len(out_rows)} rows to {out}")


# --- checks ----------------------------------------------------------------------------------------------------------

def check():
    env = env_keys()
    print("sources:")
    for s in SOURCES:
        try:
            m = load(s)
            need = ", ".join(f"{k} {'ok' if env.get(k) else 'MISSING'}" for k in m.NEEDS) or "no key needed"
            print(f"  {s:16} {m.RUNS_ON:6} {m.COUNTRY or 'any':4} {need}")
        except Exception as e:  # noqa: BLE001
            print(f"  {s:16} cannot load here: {type(e).__name__}: {e}")
    db = run_sql.connect()
    if not db.execute("select to_regclass('public.people_find_jobs')").fetchone()[0]:
        print("tables: people_find_jobs missing (run engine/sql/people_find_1.sql)")
        return
    for r in db.execute("select source, status, count(*) from people_find_jobs group by 1, 2 order by 1, 2").fetchall():
        print("  job", *r)


def try_one(source, company_id, probe=False):
    db = run_sql.connect()
    company = company_row(db, company_id)
    if not company:
        sys.exit(f"no company {company_id}")
    module = load(source)
    ctx = {"env": env_keys()}
    print(f"company {company_id}: {company['name']} | {company['website_url']} | {company['country']} | "
          f"LinkedIn {company['linkedin_urls'][:1]}")
    if probe:
        if source != "register_nz":
            sys.exit("--probe is for register_nz")
        import urllib.parse
        items = module.get(f"/entities?search-term={urllib.parse.quote(company['name'])}&page-size=5", ctx)
        print(json.dumps(items, indent=1)[:2500])
        first = (items.get("items") or [{}])[0].get("nzbn")
        if first:
            print(json.dumps(module.get(f"/entities/{first}", ctx), indent=1)[:4000])
        return
    if source == "linkedin":
        ctx["driver"] = open_chrome()
    try:
        res = module.find(company, ctx)
    finally:
        if ctx.get("driver"):
            ctx["driver"].quit()
    print(f"{res['status']}: {res['detail']}")
    for p in res["people"]:
        parsed = PN.parse(p["name"], p["title"] or "unknown", p.get("role_text", ""))
        print(f"  {'person' if parsed['is_person'] else 'NOT A PERSON'}: {p['name']} | {parsed['title'] or '-'} | "
              f"{parsed['seniority']} | {p['confidence']} | {p['linkedin_url'] or p['evidence_url']}")
    if res["company"]:
        print("company:", res["company"])
    print("(nothing saved)")


def main():
    C.utf8_console()
    ap = argparse.ArgumentParser(description="Admin > People finder runner")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--for", dest="for_seconds", type=int, default=0)
    ap.add_argument("--linkedin", action="store_true")
    ap.add_argument("--excel")
    ap.add_argument("--out")
    ap.add_argument("--try", dest="try_", nargs=2, metavar=("SOURCE", "COMPANY_ID"))
    ap.add_argument("--probe", nargs=2, metavar=("SOURCE", "COMPANY_ID"))
    a = ap.parse_args()
    if a.check:
        check()
    elif a.serve:
        serve(a.for_seconds)
    elif a.linkedin and a.excel:
        linkedin_excel(a.excel, a.out or os.path.splitext(a.excel)[0] + "_people.xlsx")
    elif a.linkedin:
        linkedin_queue()
    elif a.try_:
        try_one(a.try_[0], int(a.try_[1]))
    elif a.probe:
        try_one(a.probe[0], int(a.probe[1]), probe=True)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
