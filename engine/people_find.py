"""Admin > People finder: runs the people searches made on the admin page (people_find_jobs, engine/sql/people_find_1.sql).

    python people_find.py --check                     which sources are ready (API keys in engine/.env) + the queue
    python people_find.py --serve [--for 50]          server (cron, every minute): Find email answers -> people,
                                                      then website + register searches
    python people_find.py --emails                    only the Find email answers -> people (people_find_2.sql)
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
import re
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
    names = {k for s in SOURCES for k in load_quiet(s, "NEEDS", [])} | {"NZBN_API_BASE", "LINKEDIN_DAY_MAX"}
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


_COLUMNS = {}


def has_columns(db, table, cols):
    """the columns are there (an SQL file adds them; until it is run, what would go in them is not kept)"""
    key = (table, tuple(cols))
    if key not in _COLUMNS:
        n = db.execute("""select count(*) from information_schema.columns
                           where table_schema = 'public' and table_name = %s and column_name = any(%s)""",
                       (table, list(cols))).fetchone()[0]
        _COLUMNS[key] = n == len(cols)
    return _COLUMNS[key]


def apply_company(db, company, upd):
    """what the source learnt about the company: its register ids, ABN, LinkedIn page, size on LinkedIn"""
    if (upd.get("linkedin_members") or upd.get("company_size")) and \
            has_columns(db, "businesses", ["linkedin_members", "company_size", "company_size_at"]):
        db.execute("""update businesses set linkedin_members = coalesce(%s, linkedin_members),
                             company_size = case when %s <> '' then %s else company_size end, company_size_at = now()
                       where id = %s""",
                   (upd.get("linkedin_members"), upd.get("company_size", ""), upd.get("company_size", ""), company["id"]))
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


def run_job(db, job, ctx, deadline, pause=(0, 0), rest=None, budget=None):
    """works through the job's companies until done / stopped / out of time. Stop goes up to the caller.
    pause = seconds (min, max) after each company the source really opened; rest = (every N companies, (min, max))
    a longer break; budget() -> '' or why no more company may be opened now (raises Stop, the job goes on later)."""
    job_id, source, _ = job
    opened = 0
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
        why = budget() if budget else ""
        if why:
            raise Stop(why)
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
        if res["status"] == "skipped":         # nothing was opened (no page, wrong country): no wait needed
            continue
        opened += 1
        if rest and opened % rest[0] == 0:
            wait = random.uniform(*rest[1])
            say(f"   a break of {wait / 60:.0f} minutes after {opened} companies")
            time.sleep(wait)
        elif pause[1]:
            time.sleep(random.uniform(*pause))


# --- Find email: the best address of a person (people_email_finds, engine/sql/people_find_2.sql) -------------------------

def open_chances(cands, usable):
    """{email: chance} of the guesses still open when others were refused or bounced: their share grows, as the Email
    finder scores only the open ones (web/lib/emailFinder.ts guessScores). The domain's own pattern (t) keeps its
    chance while it is open; any other guess gets at most 50."""
    guess = [c for c in cands if not c.get("via")]
    left = [c for c in usable if not c.get("via")]
    top = next((c for c in left if c.get("t")), None)
    had_top = any(c.get("t") for c in guess)
    mass = sum(c.get("s") or 0 for c in guess if not c.get("t")) if top or not had_top else 85
    rest = sum(c.get("s") or 0 for c in left if not c.get("t"))
    out = {c["e"]: int(c.get("s") or 0) for c in usable}
    if 0 < rest < mass:                        # some were refused / bounced: the open ones share their part
        for c in left:
            if not c.get("t"):
                out[c["e"]] = min(50, round((c.get("s") or 0) * mass / rest))
    return out


def refused_of(items):
    """the asked addresses the mail server said do not exist"""
    return {e for e, (st, sm, rs) in items.items() if st == "invalid" or sm == "rejected" or "mailbox_not_found" in (rs or [])}


# Find email, rule taught (a company's format taught by hand): the taught address (t) is asked first, and only when
# the mail server refuses it are the addresses next to it asked (v: its other codes / formats, web/lib/peopleEmail.ts),
# in a second check. Most people have the taught address: one question each instead of 6-8.
# Third check (Settings > step3, any rule): when every address of the last check was refused, the guesses never asked
# (the other combinations) are asked too, marked u.
def next_step(cands, items, step3=False):
    """-> (the guesses to ask next, their mark: 'v' second check / 'u' third check); ([], '') = done"""
    if any(st == "verified" or sm == "accepted" for st, sm, _ in items.values()):
        return [], ""                            # an asked address worked
    refused = refused_of(items)
    top = next((c for c in cands if c.get("t")), None)
    more = [c for c in cands if c.get("v") and not c.get("a")] if top and top["e"] in refused else []
    if more:
        return more, "v"
    if step3 and items and set(items) <= refused:
        more = [c for c in cands if not c.get("a") and not c.get("via") and not c.get("v")]
        return (more, "u") if more else ([], "")
    return [], ""


STEP_TEXT = {"v": (" · next to the taught format", "the taught address was refused: asking the ones next to it"),
             "u": (" · the other combinations", "every asked address was refused: asking the other combinations")}


def ask_next_step(db, fid, job_id, cands, items, more, mark="v"):
    """the next check of a find: a new Email check list of `more`, the find waits for it. False = not now (50 lists
    are waiting already: tried again on the next run)."""
    if db.execute("select count(*) from email_verify_jobs where status = 'queued'").fetchone()[0] >= 50:
        return False
    refused = refused_of(items)
    ask = {c["e"] for c in more}
    new = []
    for c in cands:
        c = dict(c)
        if c.get("a") and c["e"] in refused:
            c["r"] = 1                       # kept: the next check's answers do not hold this one
        if c["e"] in ask:
            c["a"] = 1
            if mark == "u":
                c["u"] = 1
        new.append(c)
    suffix, detail = STEP_TEXT[mark]
    with db.transaction():
        label = db.execute("select label from email_verify_jobs where id = %s", (job_id,)).fetchone()
        job = db.execute(
            """insert into email_verify_jobs (kind, label, pairs_total, step)
               values ('emails', %s, %s, 'waiting for the email checker on the PC') returning id""",
            (((label[0] if label else "Find") + suffix)[:120], len(more))).fetchone()[0]
        for pos, c in enumerate(more, 1):
            db.execute("insert into email_verify_items (job_id, pos, email_raw, company, website) values (%s, %s, %s, '', '')",
                       (job, pos, c["e"][:320]))
        db.execute("""insert into email_finder_searches (job_id, domain, first_name, last_name, guess, guess_why, known, profiles)
                      select %s, domain, first_name, last_name, guess, guess_why, known, profiles
                        from email_finder_searches where job_id = %s""", (job, job_id))
        db.execute("""update people_email_finds set job_id = %s, cands = %s, asked = asked + %s, detail = %s
                       where id = %s and status = 'checking'""", (job, json.dumps(new), len(more), detail, fid))
    return True


def best_email(cands, items, marks, asked=True):
    """the person's best address -> (email, score, result, note); email '' = none.
    cands  the guesses, best first: [{e, p, s, via, a, t}] (s = the chance it is theirs when the mail server cannot
           tell, via = a public profile uses it, a = 1 when it was asked at the mail server, t = 1 the domain's pattern)
    items  {email: (status, smtp_result, reasons)} of the asked addresses the mail server answered
    marks  {email: 'worked' | 'bounced'} (Email finder: by hand, or a reply / bounce read from the mailbox)
    asked  False = the mail server was not asked (the domain said yes to every address before)
    The same order as the Email finder's verdict (web/app/admin/emails/_parts/FindTab.tsx)."""
    for c in cands:
        if marks.get(c["e"]) == "worked":
            return c["e"], 100, "worked", "a reply came from it, or it was marked as worked"
    refused = refused_of(items) | {c["e"] for c in cands if c.get("r")}     # r: refused in an earlier step
    usable = [c for c in cands if marks.get(c["e"]) != "bounced" and c["e"] not in refused]
    for c in usable:
        if items.get(c["e"], ("",))[0] == "verified":
            return c["e"], 99, "verified", "the mail server accepted it and refused a made-up address"
    for c in usable:
        if c.get("via"):
            return c["e"], 90, "profile", f"a public profile uses it ({c['via'].replace('+', ' + ')})"
    asked_list = [c["e"] for c in cands if c.get("a")]
    if asked and asked_list and all(e in refused for e in asked_list):
        n = len(asked_list)
        note = f"the mail server refused all {n}" if n == len(cands) else \
            f"the mail server refused the {n} most likely ({len(cands) - n} not asked)"
        return "", 0, "not_found", note
    chance = open_chances(cands, usable)
    guesses = [c for c in usable if chance[c["e"]] > 0]
    if not guesses:
        # asked but not answered (the mail server stopped answering for a while): no answer yet, not "not found",
        # so the person is searched again later
        silent = [c for c in usable if c.get("a")]
        if asked and silent:
            return "", 0, "no_answer", (f"the mail server did not answer {len(silent)} address"
                                        f"{'es' if len(silent) > 1 else ''}: search again later")
        return "", 0, "not_found", "no guess is left"
    best = max(guesses, key=lambda c: chance[c["e"]])          # the first of the highest
    accept_all = not asked or any(sm == "catch_all" or "accept_all" in (rs or []) for (_, sm, rs) in items.values())
    if accept_all:
        return best["e"], chance[best["e"]], "accept_all", "the mail server says yes to every address: the most likely one"
    return best["e"], chance[best["e"]], "no_answer", \
        f"no clear answer for {len(guesses)} address{'es' if len(guesses) > 1 else ''}: the most likely one"


def save_email(db, fid, person_id, email, score, result, note):
    """the answer -> the person (a published email is kept) and its people_email_finds row"""
    import psycopg
    kept = False
    try:
        with db.transaction():
            row = db.execute("select email, email_label from people where id = %s for update", (person_id,)).fetchone()
            kept = bool(row and row[0] and row[1] == "published")
            if row and not kept:
                db.execute("""update people set email = nullif(%s, ''), email_label = case when %s <> '' then 'inferred' end,
                                     email_score = %s, email_status = %s, email_checked_at = now()
                               where id = %s""", (email, email, score, result, person_id))
            text = note + ("; the published email was kept" if kept else "")
            db.execute("""update people_email_finds set status = 'done', result = %s, best_email = %s, best_score = %s,
                                 detail = %s, done_at = now() where id = %s""", (result, email, score, text[:300], fid))
    except psycopg.errors.UniqueViolation:            # another row of the same person already has this address
        db.execute("""update people_email_finds set status = 'done', result = %s, best_email = %s, best_score = %s,
                             detail = %s, done_at = now() where id = %s""",
                   (result, email, score, (note + "; another row of this person has it")[:300], fid))
    return kept


def find_settings(db):
    """Find email > Settings (engine/sql/people_find_8.sql, step3: people_find_9.sql) -> {learn, step3}. learn: None =
    off, else True / False = mark a learned format verified. A missing table or column = off."""
    if not db.execute("select to_regclass('public.email_find_settings') is not null").fetchone()[0]:
        return {"learn": None, "step3": False}
    row = (db.execute("select to_jsonb(s) from email_find_settings s where id = 1").fetchone() or [None])[0] or {}
    return {"learn": bool(row.get("learn_verified")) if row.get("learn_format") else None, "step3": bool(row.get("step3"))}


def learned_pattern(cands, email):
    """the format of a found address, if it can be learned: its guess's pattern; never one asked as a variant of a
    company format (its letters are not that pattern)"""
    c = next((c for c in cands if c.get("e") == email), None)
    pat = (c or {}).get("p") or ""
    return pat if c and not c.get("v") and re.fullmatch(r"[a-z0-9._{}\[\]-]{1,40}", pat) else ""   # email_formats check


def learn_format(db, domain, cands, email, verified):
    """a person's address found at a company without a format -> the format saved for the company (Settings >
    Learning). A format already there (saved by hand or learned) is never changed. -> the pattern saved, or ''"""
    pat = learned_pattern(cands, email)
    if not pat or not domain or not db.execute("select to_regclass('public.email_formats') is not null").fetchone()[0]:
        return ""
    if db.execute("select 1 from email_formats where domain = %s or mail_domain = %s", (domain, domain)).fetchone():
        return ""
    db.execute("""insert into email_formats (domain, pattern, mail_domain, verified, created_by)
                  values (%s, %s, '', %s, null) on conflict (domain, pattern) do nothing""", (domain, pat, verified))
    return pat


def finish_emails(db):
    """Find email searches whose check is over (or that got a new Worked / Bounced mark) -> the best address on the
    person. Returns how many were saved (0 when engine/sql/people_find_2.sql is not run yet)."""
    if not db.execute("select to_regclass('public.people_email_finds') is not null").fetchone()[0]:
        return 0
    rows = db.execute("""
        select f.id, f.person_id, f.job_id, f.rule, f.cands, coalesce(p.name, ''), coalesce(j.status, ''), f.status,
               coalesce(f.domain, '')
          from people_email_finds f
          left join email_verify_jobs j on j.id = f.job_id
          left join people p on p.id = f.person_id
         where (f.status = 'checking' and (f.job_id is null or j.status in ('done', 'stopped', 'failed')))
            or (f.status = 'done' and f.job_id is not null and f.done_at > now() - interval '60 days'
                and exists (select 1 from email_finder_feedback fb where fb.job_id = f.job_id and fb.created_at > f.done_at))
         order by f.id limit 200""").fetchall()
    opts = find_settings(db) if rows else {"learn": None, "step3": False}
    learn = opts["learn"]
    for fid, person_id, job_id, rule, cands, name, jstatus, fstatus, domain in rows:
        items, marks = {}, {}
        if job_id:
            for email, raw, st, sm, rs in db.execute(
                    """select email, email_raw, status, smtp_result, reasons from email_verify_items
                        where job_id = %s and checked_at is not null""", (job_id,)).fetchall():
                items[(email or raw or "").lower()] = (st or "", sm or "", list(rs or []))
            for email, outcome in db.execute("select email, outcome from email_finder_feedback where job_id = %s order by id",
                                             (job_id,)).fetchall():
                if outcome == "cleared":
                    marks.pop(email.lower(), None)
                else:
                    marks[email.lower()] = outcome
        more, mark = (next_step(cands or [], items, opts["step3"])
                      if rule != "accept_all_known" and jstatus == "done" and fstatus == "checking" else ([], ""))
        if more:
            if ask_next_step(db, fid, job_id, cands or [], items, more, mark):
                say(f"find email {fid}: {name}: {STEP_TEXT[mark][1]} ({len(more)})")
            continue
        email, score, result, note = best_email(cands or [], items, marks, asked=rule != "accept_all_known")
        save_email(db, fid, person_id, email, score, result, note)
        say(f"find email {fid}: {name}: {result}" + (f" {email} ({score})" if email else ""))
        if learn is not None and result in ("verified", "worked") and email:
            pat = learn_format(db, domain, cands or [], email, learn)
            if pat:
                say(f"find email {fid}: {domain}: format {pat} learned" + (" (verified)" if learn else ""))
    return len(rows)


# a domain whose mail server refused every address of this many people (30 days) and accepted none: the waiting checks
# of its other people stop (the company uses another address format or domain; asking more only looks like probing)
DOMAIN_REFUSED = 3


def stop_refusing_domains(db):
    """-> people whose waiting check was stopped because their domain refused everyone before them"""
    if not db.execute("select to_regclass('public.people_email_finds') is not null").fetchone()[0]:
        return 0
    # people refused before a format was taught (Find email > Teach the format) were asked other formats: not counted
    taught = ("""and not exists (select 1 from email_formats t where (t.domain = f.domain or t.mail_domain = f.domain)
                                                      and t.updated_at > f.done_at)"""
              if db.execute("select to_regclass('public.email_formats') is not null").fetchone()[0] else "")
    rows = db.execute(f"""
        select f.domain, count(distinct f.person_id)
          from people_email_finds f
         where f.status = 'done' and f.result = 'not_found' and f.domain <> ''
           and f.done_at > now() - interval '30 days' {taught}
           and exists (select 1 from people_email_finds o join email_verify_jobs j on j.id = o.job_id
                        where o.domain = f.domain and o.status = 'checking' and j.status = 'queued')
         group by f.domain
        having count(distinct f.person_id) >= %s
           and not exists (select 1 from email_verify_items i
                            where i.domain = f.domain and i.smtp_result in ('accepted', 'catch_all')
                              and i.checked_at > now() - interval '30 days')""", (DOMAIN_REFUSED,)).fetchall()
    stopped = 0
    for domain, n in rows:
        jobs = [j for (j,) in db.execute(
            """update email_verify_jobs j set status = 'stopped', finished_at = now(),
                      step = 'cancelled: the domain refused every address of the people before'
                 from people_email_finds f
                where f.job_id = j.id and f.domain = %s and f.status = 'checking' and j.status = 'queued'
            returning j.id""", (domain,)).fetchall()]
        if jobs:
            db.execute("""update people_email_finds set status = 'skipped', done_at = now(), detail = %s
                           where domain = %s and status = 'checking' and job_id = any(%s)""",
                       (f"not asked: {domain} refused every address of {n} people before (the company may use "
                        f"another address format or domain)", domain, jobs))
            stopped += len(jobs)
            say(f"find email: {domain} refused {n} people: {len(jobs)} waiting checks stopped")
    return stopped


SERVER_SOURCES = [s for s in SOURCES if load_quiet(s, "RUNS_ON", "") == "server"]


def serve(for_seconds):
    db = run_sql.connect()
    try:                                       # Find email answers first (quick), then the people searches
        stop_refusing_domains(db)
        finish_emails(db)
    except Exception as e:  # noqa: BLE001 - must not stop the people searches
        say(f"find email: could not save the answers: {type(e).__name__}: {str(e)[:200]}")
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


# LinkedIn limits what one account may look at; going slowly and stopping early keeps the account safe:
LINKEDIN_DAY_MAX = 20            # companies opened in 24 hours (engine/.env LINKEDIN_DAY_MAX may set it lower / higher)
LINKEDIN_PAUSE = (60, 120)       # seconds between two companies
LINKEDIN_REST = (5, (240, 480))  # after every 5 companies a break of 4..8 minutes


def linkedin_today(db):
    """LinkedIn companies opened in the last 24 hours (skipped ones were not opened)"""
    return db.execute("""select count(*) from people_find_items i join people_find_jobs j on j.id = i.job_id
                          where j.source = 'linkedin' and i.status in ('done', 'failed')
                            and i.done_at > now() - interval '24 hours'""").fetchone()[0]


def linkedin_queue():
    db = run_sql.connect()
    env = env_keys()
    try:
        day_max = max(1, int(env.get("LINKEDIN_DAY_MAX") or LINKEDIN_DAY_MAX))
    except ValueError:
        day_max = LINKEDIN_DAY_MAX
    done = linkedin_today(db)
    if done >= day_max:
        say(f"{done} LinkedIn companies were opened in the last 24 hours (limit {day_max}): try again tomorrow")
        return
    say(f"LinkedIn: {done} of {day_max} companies opened in the last 24 hours; one company every 1-2 minutes")

    def budget():
        n = linkedin_today(db)
        return f"{n} companies opened in 24 hours (limit {day_max}): goes on at the next LinkedIn run" if n >= day_max else ""

    driver = open_chrome()
    ctx = {"env": env, "driver": driver}
    try:
        while True:
            job = claim(db, ["linkedin"])
            if not job:
                say("no LinkedIn search waiting (start one on Admin > People finder)")
                return
            try:
                run_job(db, job, ctx, time.time() + 10 ** 9, pause=LINKEDIN_PAUSE, rest=LINKEDIN_REST, budget=budget)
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
    if len(rows) > LINKEDIN_DAY_MAX:
        say(f"only the first {LINKEDIN_DAY_MAX} are read today (LinkedIn limit); run again tomorrow for the rest")
        rows = rows[:LINKEDIN_DAY_MAX]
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
                time.sleep(random.uniform(*LINKEDIN_PAUSE))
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
    if db.execute("select to_regclass('public.people_email_finds')").fetchone()[0]:
        for r in db.execute("select status, result, count(*) from people_email_finds group by 1, 2 order by 1, 2").fetchall():
            print("  find email", *r)
    else:
        print("tables: people_email_finds missing (run engine/sql/people_find_2.sql)")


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
    ap.add_argument("--emails", action="store_true")
    a = ap.parse_args()
    if a.check:
        check()
    elif a.emails:
        db = run_sql.connect()
        print(f"{stop_refusing_domains(db)} stopped (domain refused everyone), {finish_emails(db)} saved")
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
