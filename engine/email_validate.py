"""
EMAIL CHECK: does every collected email really exist? Rules v6: score 0-100 (how sure we are the mailbox exists) +
verified / unverified / risky / unknown / invalid / suppressed + reasons, and apart from that the business match
(high / medium / low: does the email fit the business it was found on). Rules in email_rules.py, DNS in dns_lookup.py,
our own mailbox check in email_smtp.py.

    python email_validate.py --check          setup check: DNS, port 25, tables, counts (changes nothing)
    python email_validate.py                  DRY RUN: checks every email, CSV report, changes NOTHING in the database
                                              (DNS answers are kept on this PC: engine/state/email_dns_cache.json)
    python email_validate.py --apply          the same, then saves the results (only new / changed rows)
    python email_validate.py --apply --all    look every domain up again now (otherwise an answer is used 30 days)
    python email_validate.py --auto           for the worker: --apply, short output, skipped if a check is running
    python email_validate.py --run 12         run check #12 that was requested on the website (Admin > Email check)
    python email_validate.py --serve          the EMAIL CHECKER: runs what the website asks for (a typed email, a pasted /
                                              uploaded list, chosen companies, full checks) within seconds, and checks new
                                              emails every 5 minutes. The worker starts it by itself; Ctrl+C stops it.
    python email_validate.py --job 7          run verify job #7 (from the website) once, here
  options: --level offline|dns|smtp   offline = rules only, dns = + mail server lookup (default),
                                      smtp = + ask the mail server about the mailbox ourselves (OFF unless
                                      EMAIL_SMTP_CHECK=on in engine/.env; needs port 25, see email_smtp.py).
                                      Only servers of EMAIL_SMTP_PROVIDERS (default Google) are asked; every other
                                      domain stays unknown "not probed from this IP" (never invalid). A per-server
                                      circuit breaker pauses servers that block us or do not answer.
           --limit N                  only the first N businesses with an email (quick test)

Progress: on screen, and (with --apply / --auto / --run) in the table email_check_runs, which the website shows live.
Stop: Ctrl+C here or the Stop button on the website: what is checked so far is saved, the rest stays "unknown".
Saved in (engine/sql/email_check_1.sql): email_checks (one row per business + email), email_best (best email of each
business), email_domains (DNS answers), email_check_runs (progress). The businesses table is NOT changed.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import socket
import threading
import time
import traceback
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

import common as C
import dns_lookup as D
import email_rules as R
import email_pacing as P
import email_smtp as S
import run_sql

CACHE_FILE = os.path.join(C.STATE_DIR, "email_dns_cache.json")
FRESH_DAYS = 30             # a DNS / mailbox answer is used for 30 days, then asked again
SMTP_RETRY_HOURS = 6        # ... but a mailbox answer unknown / no_connect (greylisting, busy, blocked) after 6 hours
NO_ANSWER = ("error", "servfail")   # no DNS answer: timeout / server failure (never a 'no')
NO_ANSWER_RETRY_HOURS = 12  # such a domain is asked again after 12 hours (not on every 5-minute run)
UNREACHABLE_RUNS, UNREACHABLE_DAYS = 5, 14   # no answer on 5 runs in a row over 14+ days: unreachable_domain
STREAK_COLS = ("dns_fail_runs", "dns_fail_since")   # email_domains columns (engine/sql/email_check_4.sql)
AUTO_REFRESH_MAX = 1500     # --auto looks up at most this many OLD (stale) domains per run (new ones always)
DAILY_REFRESH_HOURS = 24    # the email checker runs a refresh when no DNS check finished in this time
                            # (switch off: EMAIL_DAILY_REFRESH=off in engine/.env, then restart the email checker)
SIZE_GUARD_MB = 390.0       # nothing is written when the database is above this (limit 400 MB)
DNS_THREADS, SMTP_THREADS = 8, 4
TABLES = ("email_domains", "email_checks", "email_best", "email_check_runs")
CMP = ("email_raw", "email", "domain", "is_primary", "status", "score", "reasons", "kind", "is_free", "domain_rel",
       "shared_with", "shared_brands", "sources", "suggestion", "dns_status", "mx_provider", "smtp_result", "level",
       "algo_version", "reason", "do_not_contact", "match_score", "business_match")
UTC = dt.timezone.utc
STOP = threading.Event()
INTERRUPTED = threading.Event()            # Ctrl+C on this PC (the email checker then ends, too)
VERIFY_TABLES = ("email_verify_jobs", "email_verify_items", "email_checker_heartbeat")
SERVE_POLL = 3.0                           # the email checker looks at the job queue every 3 seconds
AUTO_EVERY = 300                           # ... and for never-checked emails every 5 minutes
BEAT_EVERY = 20                            # its heartbeat (Admin > Email check shows "email checker online" while
                                           # the last beat is under 60 s old: web/lib/emailCheck.ts)
EXPIRE_EVERY = 60                          # jobs with no sign of life are failed at most once a minute


class Halt(Exception):
    """stop the run with a message (the run row gets it as its error)"""


def now():
    return dt.datetime.now(UTC)


def key(raw):
    """the same as SQL lower(btrim(e)): business + key = one row in email_checks"""
    return (raw or "").strip(" ").lower()


def ts_of(s):
    if not s:
        return None
    if isinstance(s, dt.datetime):
        return s if s.tzinfo else s.replace(tzinfo=UTC)
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def iso(t):
    return t.isoformat() if t else ""


def secs(s):
    return f"{s / 60:.0f} min" if s >= 90 else f"{max(s, 0):.0f} s"


def pct(a, b):
    return f"{a * 100 / b:.1f}%" if b else "-"


def env_email():
    """EMAIL_* settings from engine/.env (nothing else is read here)"""
    vals = {}
    if os.path.exists(C.ENV_FILE):
        with open(C.ENV_FILE, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip().startswith("EMAIL_"):
                        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def rules_ready(db):
    """'' when the database knows rules v6 (engine/sql/email_check_9.sql: statuses verified / unverified, the
    business-match columns), else what is missing. Jobs wait until then; nothing fails."""
    defs = dict(db.execute("""select conname, pg_get_constraintdef(oid) from pg_constraint
                               where conname in ('email_checks_status_check', 'email_verify_items_status_check',
                                                 'email_best_status_check')""").fetchall())
    bad = [c for c in ("email_checks_status_check", "email_verify_items_status_check", "email_best_status_check")
           if "'verified'" not in defs.get(c, "")]
    n = db.execute("""select count(*) from information_schema.columns where table_schema = 'public' and (
                          (table_name in ('email_checks', 'email_best') and column_name in ('reason', 'do_not_contact'))
                          or (table_name in ('email_checks', 'email_best', 'email_verify_items')
                              and column_name in ('match_score', 'business_match'))
                          or (table_name = 'email_best' and column_name = 'verified_count')
                          or (table_name = 'email_verify_items' and column_name = 'smtp_result'))""").fetchone()[0]
    return "" if not bad and n == 12 else "the database does not know rules v6 yet: run engine/sql/email_check_9.sql first"


def tables_missing(db):
    have = {r[0] for r in db.execute("select table_name from information_schema.tables where table_schema = 'public' "
                                     "and table_name = any(%s)", (list(TABLES),)).fetchall()}
    return [t for t in TABLES if t not in have]


def source_label(source, note):
    """field_sources row -> evidence label (see email_rules.SOURCE_TEXT); merge notes repeat another row: skipped"""
    if "merge #" in note:
        return None
    if source == "overture":
        return note.split("=", 1)[1].strip().lower() if note.startswith("real_source=") else "overture"
    if source == "google":
        return "website_old"            # found on the business website by the Google scraper (business_urls.xlsx)
    if source == "website_crawl":
        return "website"
    return source.lower() or None


# ------------------------------------------------------------------------------------------------ DNS cache
def load_cache():
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        bad = C.free_name(CACHE_FILE.replace(".json", "_unreadable.json"))
        os.replace(CACHE_FILE, bad)
        C.say(f"note: the DNS cache could not be read, kept it as {os.path.basename(bad)} and started a new one")
        return {}


def save_cache(cache):
    os.makedirs(C.STATE_DIR, exist_ok=True)
    tmp = CACHE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cache, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, CACHE_FILE)


def db_entry(r):
    e = {"status": r["dns_status"], "mx": list(r["mx_hosts"] or []), "has_a": r["has_a"], "error": r["dns_error"],
         "at": iso(r["dns_checked_at"]), "smtp": r["smtp_status"], "smtp_note": r["smtp_note"],
         "smtp_at": iso(r["smtp_checked_at"])}
    if r.get("dns_fail_runs"):                        # the no-answer streak (email_check_4.sql), when saved
        e["fails"], e["fail_since"] = int(r["dns_fail_runs"]), iso(r.get("dns_fail_since"))
    return e


def streak(entry):
    """(runs in a row without a DNS answer, since when) of a cache entry; (0, None) once the domain answered"""
    if not entry or entry.get("status") not in NO_ANSWER:
        return 0, None
    return int(entry.get("fails") or 1), ts_of(entry.get("fail_since")) or ts_of(entry.get("at"))


def unreachable(entry):
    """no DNS answer on UNREACHABLE_RUNS runs in a row that span at least UNREACHABLE_DAYS days"""
    runs, since = streak(entry)
    return runs >= UNREACHABLE_RUNS and bool(since) and now() - since >= dt.timedelta(days=UNREACHABLE_DAYS)


def dns_of(entry):
    """the DNS answer the rules see: None (not asked yet) or {'status': ..., 'catch_all': normal | catch_all | unknown |
    ''} (catch_all = what our mailbox check found out about the domain); status 'unreachable' after the streak above"""
    if not entry or not entry.get("status"):
        return None
    return {"status": "unreachable" if unreachable(entry) else entry["status"], "catch_all": entry.get("smtp") or ""}


def streak_cols(db):
    """True once engine/sql/email_check_4.sql added the streak columns to email_domains"""
    return db.execute("""select count(*) from information_schema.columns where table_schema = 'public'
                         and table_name = 'email_domains' and column_name = any(%s)""", (list(STREAK_COLS),)).fetchone()[0] == 2


def domain_select(db, where=""):
    return ("select domain, dns_status, mx_hosts, mx_provider, has_a, dns_error, dns_checked_at, smtp_status, smtp_note, "
            "smtp_checked_at" + (", " + ", ".join(STREAK_COLS) if streak_cols(db) else "") + " from public.email_domains" + where)


def best_count_col(db):
    """email_best column with the number of likely good emails: likely_good_count after engine/sql/email_check_6.sql,
    before that its old name valid_emails"""
    return "likely_good_count" if db.execute("""select count(*) from information_schema.columns where table_schema = 'public'
        and table_name = 'email_best' and column_name = 'likely_good_count'""").fetchone()[0] else "valid_emails"


def fold_events(rows):
    """[(email, event)] oldest first -> cleaned address -> set of events. A bounce_cleared (email_check_12.sql: a test
    click undone, or the address worked) cancels the hard_bounce before it; a later hard_bounce counts again."""
    out = defaultdict(set)
    for em, ev in rows:
        key = R.clean(em)[0]
        if ev == "bounce_cleared":
            out[key].discard("hard_bounce")
        else:
            out[key].add(ev)
    return out


def read_events(db):
    """cleaned address -> set of email_events (engine/sql/email_check_5.sql); {} until that table exists. An event counts
    for the address on every business (an unsubscribe or a bounce belongs to the address, not to one listing)."""
    if not db.execute("select to_regclass('public.email_events')").fetchone()[0]:
        return {}
    return fold_events(db.execute("select email, event from public.email_events order by event_at, id").fetchall())


def daily_refresh_on(env):
    return (env.get("EMAIL_DAILY_REFRESH", "on") or "on").strip().lower() not in ("off", "0", "no", "false")


def daily_refresh_due(db):
    """True when no DNS check (new or all) finished in the last DAILY_REFRESH_HOURS, and none failed or was stopped in
    the last hour (so a failing or stopped refresh is not started again every 5 minutes)"""
    return not db.execute("""select count(*) from public.email_check_runs where mode in ('new', 'all') and level in ('dns', 'smtp')
                             and ((status = 'done' and finished_at > now() - make_interval(hours => %s))
                               or (status in ('failed', 'stopped') and finished_at > now() - interval '1 hour'))""",
                          (DAILY_REFRESH_HOURS,)).fetchone()[0]


def merge_cache(cache, doms):
    """the newer answer wins (DNS and mailbox parts separately)"""
    for d, r in doms.items():
        e, mine = db_entry(r), cache.get(d)
        if not mine:
            cache[d] = e
            continue
        if (ts_of(e["at"]) or dt.datetime.min.replace(tzinfo=UTC)) > (ts_of(mine.get("at")) or dt.datetime.min.replace(tzinfo=UTC)):
            for k in ("status", "mx", "has_a", "error", "at"):
                mine[k] = e[k]
            for k in ("fails", "fail_since"):
                if k in e:
                    mine[k] = e[k]
                else:
                    mine.pop(k, None)
        if (ts_of(e["smtp_at"]) or dt.datetime.min.replace(tzinfo=UTC)) > (ts_of(mine.get("smtp_at")) or dt.datetime.min.replace(tzinfo=UTC)):
            for k in ("smtp", "smtp_note", "smtp_at"):
                mine[k] = e[k]
    return cache


def is_fresh(entry):
    """a definite answer is kept FRESH_DAYS. No answer (error = timeout, servfail = server failure) is asked again
    after NO_ANSWER_RETRY_HOURS; an unreachable domain (no answer on 5 runs over 14+ days) only every FRESH_DAYS"""
    if not entry or entry.get("status") in (None, ""):
        return False
    at = ts_of(entry.get("at"))
    if not at:
        return False
    if entry["status"] in NO_ANSWER:
        keep = dt.timedelta(days=FRESH_DAYS) if unreachable(entry) else dt.timedelta(hours=NO_ANSWER_RETRY_HOURS)
        return now() - at < keep
    return now() - at < dt.timedelta(days=FRESH_DAYS)


def lookup(domain):
    """one check of one domain (inside it: 2 tries, the second slower). NXDOMAIN = 'nxdomain' (definitely not there);
    no answer = 'servfail' (the domain's DNS fails) or 'error' (timeout): both mean unknown, never invalid"""
    try:
        info = D.mail_info(domain)
        st = info["status"]
        if st == "ok" and R.is_parked(info["mx"]):
            st = "parked"
        return domain, {"status": st, "mx": info["mx"][:5], "has_a": info["has_a"], "error": "", "at": iso(now())}
    except D.DnsError as e:
        st = "servfail" if e.kind == "servfail" else "error"
        return domain, {"status": st, "mx": [], "has_a": None, "error": str(e)[:200], "at": iso(now())}
    except Exception as e:  # noqa: BLE001  (one odd domain must not stop the run)
        return domain, {"status": "error", "mx": [], "has_a": None, "error": f"{type(e).__name__}: {e}"[:200], "at": iso(now())}


# ------------------------------------------------------------------------------------------------ progress row
class Run:
    """one row in email_check_runs: the website shows step / counts live; the Stop button sets stop_requested"""
    FIELDS = ("step", "pairs_total", "pairs_done", "domains_total", "domains_done")
    TABLE = "email_check_runs"

    def __init__(self, db):
        self.db, self.id, self.vals, self.counts, self._last = db, None, {}, {}, 0.0

    def _expire(self):
        self.db.execute("""update public.email_check_runs set status = 'failed', finished_at = now(),
                               error = 'no sign of life for 10 minutes (the program was closed or the PC slept)'
                           where status = 'running' and coalesce(heartbeat_at, started_at, created_at) < now() - interval '10 minutes'""")

    def active(self):
        return self.db.execute("select id, status from public.email_check_runs where status in ('queued', 'running') "
                               "order by id limit 1").fetchone()

    def start(self, source, mode, level):
        self._expire()
        act = self.active()
        if act:
            return act
        try:
            self.id = self.db.execute("""insert into public.email_check_runs
                                             (source, mode, level, status, step, started_at, heartbeat_at, claimed_by, algo_version)
                                         values (%s, %s, %s, 'running', 'starting', now(), now(), %s, %s) returning id""",
                                      (source, mode, level, socket.gethostname()[:60], R.ALGO_VERSION)).fetchone()[0]
        except Exception:  # noqa: BLE001  (another check started at the same moment: the unique index said no)
            return self.active() or (0, "running")
        return None

    def claim(self, run_id):
        self._expire()
        row = self.db.execute("""update public.email_check_runs set status = 'running', step = 'starting', started_at = now(),
                                     heartbeat_at = now(), claimed_by = %s, algo_version = %s
                                 where id = %s and status = 'queued' returning mode, level""",
                              (socket.gethostname()[:60], R.ALGO_VERSION, run_id)).fetchone()
        if row:
            self.id = run_id
        return row

    def update(self, step=None, force=False, save_counts=False, **counts):
        """step = what it does now: the website turns its first words into the step bar (web/lib/emailSteps.ts
        phaseOf: 'reading emails', 'rules checked' / 'checking N emails', 'DNS...', 'mailbox check...', 'scoring' /
        'scored' / 'checked N of M emails', 'saving results'). save_counts: also write self.counts (step tally)"""
        if step is not None:
            self.vals["step"] = step
        self.vals.update({k: v for k, v in counts.items() if k in self.FIELDS})
        if not self.id:
            return
        t = time.monotonic()
        if not force and not save_counts and t - self._last < 3:
            return
        self._last = t
        from psycopg.types.json import Jsonb
        vals = dict(self.vals, **({"counts": Jsonb(self.counts)} if save_counts else {}))
        cols = ", ".join(f"{k} = %s" for k in vals)
        row = self.db.execute(f"update public.{self.TABLE} set {cols}, heartbeat_at = now() where id = %s "
                              "returning stop_requested", (*vals.values(), self.id)).fetchone()
        if row and row[0] and not STOP.is_set():
            STOP.set()
            C.say("Stop was pressed on the website: finishing with what is checked so far ...")

    def finish(self, status, error=""):
        if not self.id:
            return
        from psycopg.types.json import Jsonb
        step = {"done": "finished", "stopped": "stopped (what was checked is saved)", "failed": "failed"}[status]
        self.counts["last_step"] = self.vals.get("step", "")
        self.db.execute(f"""update public.{self.TABLE} set status = %s, step = %s, counts = %s, error = %s,
                                finished_at = now(), heartbeat_at = now() where id = %s""",
                        (status, step, Jsonb(self.counts), C.redact(error)[:1000], self.id))


class JobRun(Run):
    """one row in email_verify_jobs (Admin > Email check > Verify / Database): same progress columns"""
    TABLE = "email_verify_jobs"
    SELECT = "id, kind, label, business_ids"

    def _expire(self):
        self.db.execute("""update public.email_verify_jobs set status = 'failed', finished_at = now(),
                               error = 'no sign of life for 10 minutes (the program was closed or the PC slept)'
                           where status = 'running' and coalesce(heartbeat_at, started_at, created_at) < now() - interval '10 minutes'""")

    _expired_at = 0.0                      # last _expire (monotonic): the queue look every SERVE_POLL s skips it

    def claim_next(self, job_id=None):
        """the oldest waiting job (or job_id); two email checkers never get the same one (skip locked)"""
        if job_id or time.monotonic() - JobRun._expired_at >= EXPIRE_EVERY:
            JobRun._expired_at = time.monotonic()
            self._expire()
        ready = None
        if not job_id:                     # pacing (email_pacing.py): a job typed with --job is never held
            try:
                ready, waiting = P.ready_jobs(self.db)
                P.mark_waiting(self.db, waiting)
            except Exception as e:  # noqa: BLE001
                ready = None
                C.say(f"(pacing not read, jobs taken as before: {C.redact(e)[:200]})")
            if ready == []:
                return None
        pick = ("select id from public.email_verify_jobs where status = 'queued' and id = %s for update skip locked"
                if job_id or ready is not None
                else "select id from public.email_verify_jobs where status = 'queued' order by id limit 1 for update skip locked")
        args = [job_id] if job_id else [] if ready is None else [ready[0]]
        row = self.db.execute(f"""update public.email_verify_jobs set status = 'running', step = 'starting', started_at = now(),
                                      heartbeat_at = now(), claimed_by = %s
                                  where id = ({pick}) returning {self.SELECT}""",
                              (socket.gethostname()[:60], *args)).fetchone()
        if row:
            self.id = row[0]
        return row


class NoRun(Run):
    """dry run: progress on screen only"""

    def __init__(self):
        super().__init__(None)

    def update(self, step=None, force=False, **counts):
        pass

    def finish(self, status, error=""):
        pass


# ------------------------------------------------------------------------------------------------ 1. read
@dataclass
class Pair:
    bid: int
    name: str
    url: str
    site: str
    raw: str
    key: str
    primary: bool
    f: R.Facts
    events: tuple = ()                  # email_events of this address (email_check_5.sql)


def read_data(db, have_tables):
    from psycopg.rows import dict_row
    q = lambda sql, *a: db.execute(sql, a).fetchall()
    biz = q("""select b.id, coalesce(b.name, ''), coalesce(b.website_url, ''), coalesce(b.domain, ''), b.email,
                      coalesce(b.emails, '{}'::text[]), coalesce(b.suburb, ''), coalesce(l.city, '')
               from public.businesses b
               left join public.locations l on l.id = b.location_id
               where b.merged_into_id is null
                 and (coalesce(btrim(b.email), '') <> '' or cardinality(coalesce(b.emails, '{}'::text[])) > 0)
               order by b.id""")
    merged = dict(q("select id, merged_into_id from public.businesses where merged_into_id is not null"))

    def survivor(bid):
        for _ in range(10):
            if bid not in merged:
                break
            bid = merged[bid]
        return bid

    src = defaultdict(set)              # (business, cleaned email) -> evidence labels
    for bid, source, note, value in q("""select business_id, coalesce(source, ''), coalesce(note, ''), value
                                          from public.field_sources
                                          where field in ('email', 'emails') and coalesce(value, '') <> ''"""):
        lab = source_label(source, note)
        if lab:
            src[(survivor(bid), R.clean(value)[0])].add(lab)
    evidence = defaultdict(list)       # (business, email) -> where the crawler found it (email_check_3_2.sql)
    if db.execute("select to_regclass('public.email_evidence')").fetchone()[0]:
        for bid, em, url, method, ptype, methods, ptypes, foot, credit in q(
                """select business_id, email, page_url, method, page_type, methods, page_types, in_footer, credit
                   from public.email_evidence"""):
            evidence[(survivor(bid), R.clean(em)[0])].append(
                {"page_url": url, "method": method, "page_type": ptype, "methods": methods, "page_types": ptypes,
                 "in_footer": foot, "credit": credit})
    people = defaultdict(list)
    for bid, first, last in q("""select business_id, lower(coalesce(first_name, '')), lower(coalesce(last_name, ''))
                                  from public.people
                                  where coalesce(is_person, false) and duplicate_of is null and business_id is not null"""):
        people[survivor(bid)].append((re.sub(r"[^a-z]", "", first), re.sub(r"[^a-z]", "", last)))

    events = read_events(db)
    pairs = []
    for bid, name, url, dom, email, emails, suburb, city in biz:
        site = R.own_site(url, dom)
        prim = key(email) if email and email.strip(" ") else None
        seen = set()
        for raw in ([email] if email else []) + list(emails):
            if raw is None or not raw.strip(" "):
                continue
            k = key(raw)
            if k in seen:
                continue
            seen.add(k)
            f = R.analyse(raw, site, name, places=(suburb, city), people=people.get(bid, ()),
                          sources=src.get((bid, R.clean(raw)[0]), ()), evidence=evidence.get((bid, R.clean(raw)[0]), ()))
            pairs.append(Pair(bid, name, url, site, raw, k, k == prim, f, tuple(sorted(events.get(f.email or R.clean(raw)[0], ())))))
    R.apply_sharing([(p.f, p.bid, p.site, p.name) for p in pairs])

    saved, doms, best = {}, {}, {}
    if have_tables:
        cur = db.cursor(row_factory=dict_row)
        saved = {(r["business_id"], r["raw_key"]): r for r in cur.execute(
            f"select id, business_id, raw_key, is_current, checked_at, smtp_checked_at, {', '.join(CMP)} from public.email_checks")}
        doms = {r["domain"]: r for r in cur.execute(domain_select(db))}
        best = {r["business_id"]: r for r in cur.execute(
            f"select business_id, email, status, score, emails, {best_count_col(db)} as likely_good_count, reason, do_not_contact, "
            "verified_count, business_match, match_score from public.email_best")}
    return pairs, saved, doms, best


# ------------------------------------------------------------------------------------------------ 2. DNS
def dns_phase(todo, cache, run, quiet):
    """look up the mail servers of the domains in todo: each domain once (todo has no repeats)"""
    todo = list(dict.fromkeys(todo))
    total, done, failed = len(todo), 0, 0
    t0 = last = time.monotonic()
    what = "DNS"
    run.update(f"{what}: 0 of {total:,} domains", force=True, domains_total=total, domains_done=0)
    if not quiet:
        C.say(f"{what}: looking up the mail servers of {total:,} domains (about {secs(total / D.RATE * 1.1)}) ...")
    ex = ThreadPoolExecutor(DNS_THREADS)
    futs = [ex.submit(lookup, d) for d in todo]
    seen = set()

    def take(fut):
        nonlocal done, failed
        d, entry = fut.result()
        if d in seen:
            return
        seen.add(d)
        old = cache.get(d) or {}
        for k in ("smtp", "smtp_note", "smtp_at"):          # keep the mailbox answers
            if k in old:
                entry[k] = old[k]
        if entry["status"] in NO_ANSWER:                     # one more run without an answer (once per run: no repeats)
            runs, since = streak(old)
            entry["fails"], entry["fail_since"] = (runs + 1, iso(since)) if runs else (1, entry["at"])
        cache[d] = entry
        done += 1
        failed += entry["status"] == "error"

    try:
        for fut in as_completed(futs):
            take(fut)
            if done >= 100 and failed == done:
                raise Halt("every DNS lookup fails: is the internet down? (or set EMAIL_DNS_SERVERS=1.1.1.1 in engine/.env)")
            run.update(f"{what}: {done:,} of {total:,} domains", domains_done=done)
            t = time.monotonic()
            if not quiet and (t - last >= 10 or done == total):
                last = t
                rate = done / max(t - t0, 0.001)
                C.say(f"  {what} {done:,} / {total:,} ({done * 100 // total}%)  failed {failed:,}  about {secs((total - done) / rate)} left")
            if done % 500 == 0:
                save_cache(cache)
            if STOP.is_set():
                break
    except KeyboardInterrupt:
        STOP.set()
        INTERRUPTED.set()
        C.say("Ctrl+C: stopping the lookups, then saving what is done (Ctrl+C again = quit without saving) ...")
    finally:
        ex.shutdown(wait=True, cancel_futures=True)
        for fut in futs:
            if fut.done() and not fut.cancelled() and fut.exception() is None:
                take(fut)
        save_cache(cache)
    run.update(f"{what}: {done:,} of {total:,} domains", force=True, domains_done=done)
    return done, failed


# ------------------------------------------------------------------------------------------------ 3. mailbox (optional)
BREAKER = S.Breaker()                      # per mail-server host: paused / blocked hosts are not asked (email_smtp.py)
CHECKER = f"email-checker@{socket.gethostname()}"[:60]   # this machine: its IP status and breaker rows are its own
DEFAULT_PROVIDERS = "Google"               # from a home IP only Google's mail servers gave clear answers (2026-12-26)
IP_TEST_HOURS = 6                          # the email checker tests its own IP (email_smtp.self_test) this often
SMTP_NO_ANSWER = ("unknown", "no_connect", "blocked")    # asked again after SMTP_RETRY_HOURS (never invalid)


def smtp_on(env):
    """our own SMTP mailbox check (email_smtp.py) is OFF unless EMAIL_SMTP_CHECK=on"""
    return (env.get("EMAIL_SMTP_CHECK", "off") or "off").strip().lower() in ("on", "1", "yes", "true")


def smtp_bulk(env):
    """the 5-minute look for new emails and full checks ask the mailbox only with EMAIL_SMTP_BULK=on as well. Default
    off: only what you verify yourself on the website (a typed email, a list, chosen companies) is asked, so a home
    connection never sends thousands of mailbox questions by itself"""
    return smtp_on(env) and (env.get("EMAIL_SMTP_BULK", "off") or "off").strip().lower() in ("on", "1", "yes", "true")


def smtp_relay(env):
    """EMAIL_SMTP_RELAY=user@host[:port]: the SMTP talk runs on that host over SSH (email_smtp.py, RELAY). Sets it up
    in email_smtp and returns the relay host name ('' = this machine talks to the mail servers itself)"""
    S.RELAY = (env.get("EMAIL_SMTP_RELAY") or "").strip()
    S.RELAY_KEY = (env.get("EMAIL_SMTP_RELAY_KEY") or "").strip()
    return S.relay_label()


def smtp_providers(env):
    """EMAIL_SMTP_PROVIDERS (default Google, with a relay: all): the mail providers whose servers this machine asks.
    'all' = every server (for a server with a clean IP and its own reverse DNS). Every other domain gets not_probed:
    unknown, never invalid. Why: from a home IP on the Spamhaus PBL most providers refuse the question (Hostinger:
    550 5.7.1 blocked using Spamhaus), while Google answers the mailbox question itself (250 / 550 5.1.1)."""
    raw = (env.get("EMAIL_SMTP_PROVIDERS") or ("all" if smtp_relay(env) else DEFAULT_PROVIDERS)).strip()
    return {p.strip().lower() for p in re.split(r"[,;]+", raw) if p.strip()}


def host_provider(host):
    """the mail provider of one mail server host (R.MX_PROVIDERS names, else its organisation domain)"""
    for suf, label in R.MX_PROVIDERS:
        if host == suf or host.endswith("." + suf):
            return label
    return R.org_domain(host)


def probe_allowed(mx, providers):
    """True when the domain's first mail server belongs to a provider this machine asks"""
    return bool(mx) and ("all" in providers or host_provider(mx[0]).lower() in providers)


def smtp_mode(env):
    """one line for the admin page and --check: what our mailbox check does on this machine"""
    if not smtp_on(env):
        return "mailbox check OFF (EMAIL_SMTP_CHECK)"
    if not env.get("EMAIL_CHECK_HELO") or not env.get("EMAIL_CHECK_FROM"):
        return "mailbox check ON but no identity (EMAIL_CHECK_HELO / EMAIL_CHECK_FROM)"
    prov = smtp_providers(env)
    who = "every mail server" if "all" in prov else "only " + ", ".join(sorted(p.title() for p in prov)) + " mail servers"
    via = f" from the relay host {smtp_relay(env)} (SSH)" if smtp_relay(env) else ""
    return f"mailbox check ON: asks {who}{via}; others stay unknown (not probed from this IP)" + \
        ("; automatic checks too (EMAIL_SMTP_BULK)" if smtp_bulk(env) else "; only checks started on the website")


def smtp_fresh(result, at):
    """True while a saved mailbox answer is still good: 30 days, but unknown / no_connect / blocked only
    SMTP_RETRY_HOURS; not_probed never (it is our own choice, made again every time)"""
    if not result or not at or result == "not_probed":
        return False
    keep = dt.timedelta(hours=SMTP_RETRY_HOURS) if result in SMTP_NO_ANSWER else dt.timedelta(days=FRESH_DAYS)
    return now() - at < keep


def smtp_ready(env):
    """(helo, sender, port, providers) when our own mailbox check is on and has an identity, else None. Port 25 is not
    tested here: an unstable line is handled per mail server by the circuit breaker (no_connect -> paused)"""
    if not smtp_on(env):
        return None
    helo, sender = env.get("EMAIL_CHECK_HELO", ""), env.get("EMAIL_CHECK_FROM", "")
    if not helo or not sender:
        C.say("mailbox check skipped: EMAIL_CHECK_HELO and EMAIL_CHECK_FROM are not set in engine/.env (see email_smtp.py)")
        return None
    relay = smtp_relay(env)
    if relay:                              # HELO = the relay host's own name (its reverse DNS), not ours
        helo = (env.get("EMAIL_SMTP_RELAY_HELO") or relay).strip()
    return helo, sender, int(env.get("EMAIL_CHECK_PORT", "25") or 25), smtp_providers(env)


def _has_table(db, name):
    try:
        return bool(db.execute("select to_regclass(%s) is not null", (f"public.{name}",)).fetchone()[0])
    except Exception:  # noqa: BLE001
        return False


def breaker_load(db):
    """the breaker rows this machine saved before (engine/sql/email_check_10.sql); nothing when the table is missing"""
    if db is None or not _has_table(db, "email_smtp_hosts"):
        return
    BREAKER.load(db.execute("""select host, state, reason, fails, trips, last_code, last_text, paused_until, last_ok_at,
                                      last_fail_at, provider from public.email_smtp_hosts where checker = %s""",
                            (CHECKER,)).fetchall())


def breaker_save(db):
    """changed breaker rows -> email_smtp_hosts (the admin page shows them). Never stops a check: trouble is printed"""
    if db is None:
        return
    rows = BREAKER.rows()
    if not rows:
        return
    try:
        if not _has_table(db, "email_smtp_hosts"):
            return
        with db.transaction():
            db.cursor().executemany(
                """insert into public.email_smtp_hosts (checker, host, provider, state, reason, fails, trips, last_code,
                       last_text, paused_until, last_ok_at, last_fail_at, updated_at)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                   on conflict (checker, host) do update set provider = excluded.provider, state = excluded.state,
                       reason = excluded.reason, fails = excluded.fails, trips = excluded.trips,
                       last_code = excluded.last_code, last_text = excluded.last_text,
                       paused_until = excluded.paused_until, last_ok_at = excluded.last_ok_at,
                       last_fail_at = excluded.last_fail_at, updated_at = now()""",
                [(CHECKER, h, d["provider"] or host_provider(h), d["state"], d["reason"] or "", d["fails"], d["trips"],
                  d["code"] or 0, d["text"] or "", d["until"], d["ok_at"], d["fail_at"]) for h, d in rows])
    except Exception as e:  # noqa: BLE001
        C.say(f"(could not save the mail server pauses: {C.redact(e)[:200]})")


def ip_self_test(env):
    """does our own domain's mail server answer THIS IP? -> (status, the server's words, host). status: ok | blocked |
    unknown | no_connect | off. One connection, RCPT TO our own sender address only (email_smtp.self_test)."""
    ident = smtp_ready(env)
    if not ident:
        return "off", smtp_mode(env), ""
    if (env.get("EMAIL_IP_SELF_TEST", "on") or "on").strip().lower() in ("off", "0", "no", "false"):
        return "off", "IP self test switched off (EMAIL_IP_SELF_TEST=off)", ""
    helo, sender, port, _ = ident
    dom = sender.rsplit("@", 1)[-1].lower()
    try:
        info = D.mail_info(dom)
    except D.DnsError as e:
        return "unknown", f"the DNS of {dom} gave no answer: {e}"[:300], ""
    if info.get("status") != "ok" or not info.get("mx"):
        return "unknown", f"{dom} has no mail server (DNS: {info.get('status')})", ""
    st, host, words = S.self_test(info["mx"], helo, sender, port, breaker=BREAKER)
    return st, words, host


def smtp_probe(by_dom, cache, ident, run, quiet):
    """{domain: {emails}} -> {email: (accepted | catch_all | rejected | unknown | blocked | no_connect | not_probed,
    checked_at)}. Domains whose mail server is not of a provider we ask from here: not_probed, no connection. What a
    domain said about a made-up address goes to cache[domain]['smtp'] (normal | catch_all | unknown)."""
    helo, sender, port, providers = ident
    out, t = {}, now()
    for d in list(by_dom):
        mx = (cache.get(d) or {}).get("mx") or []
        if not probe_allowed(mx, providers):
            e = cache.setdefault(d, {})
            e["smtp_note"] = f"not probed from this IP ({host_provider(mx[0]) if mx else 'no'} mail server)"[:200]
            for em in by_dom.pop(d):
                out[em] = ("not_probed", t)
    jobs = [(d, sorted(ems)[i:i + S.MAX_PER_SESSION]) for d, ems in by_dom.items()
            for i in range(0, len(ems), S.MAX_PER_SESSION)]
    done = 0
    if not jobs:
        return out
    run.update(f"mailbox check: 0 of {len(jobs):,} batches", force=True)
    if not quiet:
        C.say(f"mailbox check: {sum(len(e) for e in by_dom.values()):,} addresses on {len(by_dom):,} domains "
              f"({len(out):,} addresses not probed from this IP) ...")
    ex = ThreadPoolExecutor(SMTP_THREADS)
    futs = {ex.submit(S.probe_domain, cache[d]["mx"], ems, helo, sender, port, breaker=BREAKER): d for d, ems in jobs}
    try:
        for fut in as_completed(futs):
            d = futs[fut]
            res, catch_all, note = fut.result()
            e = cache.setdefault(d, {})
            if catch_all is not None or not e.get("smtp"):
                e["smtp"] = "catch_all" if catch_all else "normal" if catch_all is False else "unknown"
            e["smtp_note"], e["smtp_at"] = note[:200], iso(now())
            for em, verdict in res.items():
                out[em] = ("catch_all" if verdict == "accepted" and catch_all else verdict, now())
            done += 1
            run.update(f"mailbox check: {done:,} of {len(jobs):,} batches")
            if STOP.is_set():
                break
    except KeyboardInterrupt:
        STOP.set()
        C.say("Ctrl+C: stopping the mailbox check, then saving what is done ...")
    finally:
        ex.shutdown(wait=True, cancel_futures=True)
        save_cache(cache)
        breaker_save(run.db)
    return out


def smtp_phase(work, cache, saved, env, mode, run, quiet):
    if not smtp_on(env):
        C.say("own mailbox check (SMTP) is OFF: set EMAIL_SMTP_CHECK=on in engine/.env")
        return {}, "dns"
    ident = smtp_ready(env)
    if not ident:
        return {}, "dns"
    by_dom = defaultdict(set)
    for p in work:
        d = p.f.domain
        if p.f.hard or not d or (cache.get(d) or {}).get("status") != "ok":
            continue
        old = saved.get((p.bid, p.key))
        if mode != "all" and old and smtp_fresh(old["smtp_result"], old["smtp_checked_at"]):
            continue
        by_dom[d].add(p.f.email)
    return smtp_probe(by_dom, cache, ident, run, quiet), "smtp"


# ------------------------------------------------------------------------------------------------ 4. score
def score_all(work, cache, saved, smtp_now):
    """mailbox answer: our own SMTP answer of this run, else our own saved one (used for FRESH_DAYS days)"""
    rows, t = [], now()
    for p in work:
        d = cache.get(p.f.domain) if p.f.domain and not p.f.hard else None
        dns = dns_of(d)
        sm, sm_at = "", None
        if p.f.email in smtp_now:
            sm, sm_at = smtp_now[p.f.email]
        else:
            old = saved.get((p.bid, p.key))
            if old and old["smtp_result"] and old["level"] == "smtp" and old["smtp_checked_at"] and \
                    t - old["smtp_checked_at"] < dt.timedelta(days=FRESH_DAYS):
                sm, sm_at = old["smtp_result"], old["smtp_checked_at"]
        st, pts, why = R.score(p.f, dns, sm, events=p.events)
        m_pts, m_lab, _ = R.match_for(p.f, st)
        rows.append({
            "business_id": p.bid, "email_raw": p.raw, "raw_key": p.key, "email": p.f.email or "",
            "domain": p.f.domain or "", "is_primary": p.primary, "status": st, "score": pts, "reasons": why,
            "kind": p.f.kind, "is_free": p.f.free, "domain_rel": p.f.rel, "shared_with": p.f.shared_with,
            "shared_brands": p.f.shared_brands, "sources": list(p.f.sources), "suggestion": p.f.suggestion,
            "dns_status": d["status"] if dns else "", "mx_provider": R.mx_provider(d.get("mx") or [], p.f.domain) if d else "",
            "smtp_result": sm, "smtp_checked_at": sm_at,
            "level": "smtp" if sm and sm != "not_probed" else "dns" if dns else "offline",
            "algo_version": R.ALGO_VERSION, "_dns_at": ts_of(d.get("at")) if d else None,
            "reason": R.main_reason(why, st), "do_not_contact": R.do_not_contact(st, why),
            "match_score": m_pts, "business_match": m_lab,
        })
    return rows


BEST_CMP = ("email", "status", "score", "emails", "likely_good_count", "verified_count", "reason", "do_not_contact",
            "business_match", "match_score")


def best_key(r):
    """the best email of a business: best status, then best fit to the business, then score, then the main email"""
    return R.STATUS_RANK.get(r["status"], 0), r["match_score"], r["score"], r["is_primary"]


def compare(rows, saved, best_saved, all_keys, all_bids):
    """marks every row new / changed / re-checked / same; returns the best-email rows that changed and the ids of
    saved rows whose email is no longer on the business"""
    t = now()
    for r in rows:
        old = saved.get((r["business_id"], r["raw_key"]))
        if not old:
            r["_change"] = "new"
        elif not old["is_current"] or any(old[c] != r[c] for c in CMP):
            r["_change"] = "changed"
        elif (r["_dns_at"] and r["_dns_at"] > old["checked_at"]) or (r["smtp_checked_at"] and r["smtp_checked_at"] != old["smtp_checked_at"]):
            r["_change"] = "re-checked"           # same result, but the domain / mailbox was verified again
        else:
            r["_change"] = "same"
        r["checked_at"] = old["checked_at"] if r["_change"] == "same" else t
    by_biz = defaultdict(list)
    for r in rows:
        by_biz[r["business_id"]].append(r)
    best_rows, best_of = [], {}
    for bid, rs in by_biz.items():
        br = max(rs, key=best_key)                                                              # = R.best
        b = (br["email"] or br["email_raw"].strip(), br["status"], br["score"])
        best_of[bid] = b[0]
        n_ver = sum(r["status"] == "verified" for r in rs)
        new = {"business_id": bid, "email": b[0], "status": b[1], "score": b[2], "emails": len(rs),
               "likely_good_count": n_ver, "verified_count": n_ver,      # likely_good_count: the old column, same number
               "reason": br["reason"], "do_not_contact": br["do_not_contact"],
               "business_match": br["business_match"], "match_score": br["match_score"]}
        old = best_saved.get(bid)
        if not old or any(old[c] != new[c] for c in BEST_CMP):
            best_rows.append(new)
    for bid, old in best_saved.items():                 # businesses that have no email any more (or were merged)
        if bid not in all_bids and old["status"] != "none":
            best_rows.append({"business_id": bid, "email": "", "status": "none", "score": 0, "emails": 0, "likely_good_count": 0,
                              "verified_count": 0, "reason": "", "do_not_contact": False, "business_match": "", "match_score": 0})
    gone = [old["id"] for k, old in saved.items() if old["is_current"] and k not in all_keys]
    return best_rows, best_of, gone


# ------------------------------------------------------------------------------------------------ 5. report + summary
def write_report(rows, pairs_by_key, best_of, ts):
    os.makedirs(C.REPORTS, exist_ok=True)
    path = C.free_name(os.path.join(C.REPORTS, f"email_check_{ts}.csv"))
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["business_id", "business", "website", "email_as_collected", "email", "status", "score", "business_match",
                    "match_score", "mailbox_check", "main_reason", "why",
                    "reason_codes", "kind", "email_domain_vs_website", "other_businesses_with_it", "organisations_using_it",
                    "found_by", "dns", "mail_provider", "typo_suggestion", "primary_email", "best_email_of_business", "change"])
        for r in sorted(rows, key=lambda x: (x["business_id"], not x["is_primary"])):
            p = pairs_by_key[(r["business_id"], r["raw_key"])]
            w.writerow([r["business_id"], p.name, p.url, r["email_raw"], r["email"], r["status"], r["score"],
                        r["business_match"], r["match_score"], r["smtp_result"] or "not tested",
                        R.REASON_TEXT.get(R.main_reason(r["reasons"], r["status"]), ""), R.explain(r["reasons"]), " ".join(r["reasons"]), r["kind"], r["domain_rel"], r["shared_with"],
                        r["shared_brands"], ", ".join(R.SOURCE_TEXT.get(s, s) for s in r["sources"]), r["dns_status"],
                        r["mx_provider"], r["suggestion"], "yes" if r["is_primary"] else "",
                        "yes" if best_of.get(r["business_id"]) == (r["email"] or r["email_raw"].strip()) else "", r["_change"]])
    return path


def summary(rows, best_rows_all, n_biz, counts, quiet):
    st = Counter(r["status"] for r in rows)
    total = len(rows)
    bb = best_rows_all.values()
    usable = [r for r in rows if r["status"] not in ("invalid", "suppressed")]
    counts.update({"pairs": total, **{k: st[k] for k in R.STATUSES}, "businesses": n_biz,
                   **{f"businesses_{k}": sum(b["status"] == k for b in bb) for k in ("verified", "unverified", "risky")},
                   **{f"match_{k}": sum(r["business_match"] == k for r in usable) for k in ("high", "medium", "low")},
                   **{f"businesses_match_{k}": sum(b["business_match"] == k and b["status"] not in ("invalid", "suppressed")
                                                   for b in bb) for k in ("high", "medium", "low")}})
    if quiet:
        return
    C.say("")
    C.say(f"emails checked: {total:,} (businesses with an email: {n_biz:,}, different addresses: "
          f"{len({r['email'] for r in rows}):,}, domains: {len({r['domain'] for r in rows if r['domain']}):,})")
    C.say(f"  {'status':11} {'emails':>8} {'share':>7}   meaning")
    for s, meaning in (("verified", "the mail server accepted the mailbox (score 80-100)"),
                       ("unverified", "format, domain and mail server fine; the mailbox was NOT tested (score up to 30)"),
                       ("risky", "mail server says yes to every address, or a parked / unreachable domain"),
                       ("invalid", "do not use (reason below)"),
                       ("unknown", f"no clear answer yet (DNS or mail server): asked again (DNS after {NO_ANSWER_RETRY_HOURS} h)"),
                       ("suppressed", "do not contact: no-reply, unsubscribed, complained or on the do-not-contact list")):
        C.say(f"  {s:11} {st[s]:>8,} {pct(st[s], total):>7}   {meaning}")
    C.say(f"business match (usable emails): high {counts['match_high']:,}, medium {counts['match_medium']:,}, "
          f"low {counts['match_low']:,}")
    C.say(f"businesses: best email verified {counts['businesses_verified']:,}, unverified {counts['businesses_unverified']:,}, "
          f"risky {counts['businesses_risky']:,}; best email fits the business: high {counts['businesses_match_high']:,} "
          f"({pct(counts['businesses_match_high'], n_biz)}), medium {counts['businesses_match_medium']:,}, "
          f"low {counts['businesses_match_low']:,}")
    inv = Counter(R.main_reason(r["reasons"], "invalid") for r in rows if r["status"] == "invalid" and r["reasons"])
    C.say("why invalid: " + ", ".join(f"{R.REASON_TEXT.get(k, k)} {v:,}" for k, v in inv.most_common(9)))
    risky = Counter(R.main_reason(r["reasons"], "risky") for r in rows if r["status"] == "risky" and r["reasons"])
    C.say("risky because: " + ", ".join(f"{R.REASON_TEXT.get(k, k)} {v:,}" for k, v in risky.most_common(7)))
    shared = Counter()                       # address -> how many businesses use it
    for r in rows:
        if r["shared_with"] >= 2:
            shared[(r["email"], r["status"])] = max(shared[(r["email"], r["status"])], r["shared_with"] + 1)
    top = shared.most_common(12)
    if top:
        C.say("most shared addresses (businesses, status): " + ", ".join(f"{e} {n} {s}" for (e, s), n in top))


# ------------------------------------------------------------------------------------------------ 6. save
def save(db, run, rows, dom_rows, gone, best_rows, saved, best_saved, ts, quiet):
    if rules_ready(db):
        raise Halt(rules_ready(db))
    s0 = run_sql.size_mb(db)
    if s0 > SIZE_GUARD_MB:
        raise Halt(f"database is {s0} MB: too close to the 400 MB limit, nothing saved")
    todo = [r for r in rows if r["_change"] != "same"]
    old_checks = [saved[(r["business_id"], r["raw_key"])] for r in todo if (r["business_id"], r["raw_key"]) in saved]
    gone_set = set(gone)
    old_gone = [o for o in saved.values() if o["id"] in gone_set]
    old_best = [best_saved[b["business_id"]] for b in best_rows if b["business_id"] in best_saved]
    bak = ""
    if old_checks or old_gone or old_best:            # rows that will be overwritten: their old values first
        bak = C.free_name(os.path.join(C.ROOT, "data", "backups", f"email_check_before_{ts}.csv"))
        os.makedirs(os.path.dirname(bak), exist_ok=True)
        with open(bak, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["table", "business_id", "email_key", "status", "score", "reasons", "is_current", "checked_at"])
            for o in old_checks + old_gone:
                w.writerow(["email_checks", o["business_id"], o["raw_key"], o["status"], o["score"], " ".join(o["reasons"]),
                            o["is_current"], iso(o["checked_at"])])
            for o in old_best:
                w.writerow(["email_best", o["business_id"], o["email"], o["status"], o["score"], "", "", ""])
    run.update("saving results", force=True)
    t = now()
    with db.transaction():
        n_dom = save_domains(db, dom_rows)
        ins = upd = 0
        if todo:
            cols = ["business_id", "email_raw", "raw_key", "email", "domain", "is_primary", "status", "score", "reasons",
                    "kind", "is_free", "domain_rel", "shared_with", "shared_brands", "sources", "suggestion", "dns_status",
                    "mx_provider", "smtp_result", "smtp_checked_at", "level", "algo_version", "checked_at", "reason",
                    "do_not_contact", "match_score", "business_match"]
            types = ["int8", "text", "text", "text", "text", "bool", "text", "int2", "text[]", "text", "bool", "text", "int4",
                     "int4", "text[]", "text", "text", "text", "text", "timestamptz", "text", "int2", "timestamptz", "text",
                     "bool", "int2", "text"]
            db.execute("create temp table _ec (" + ", ".join(f"{c} {ty}" for c, ty in zip(cols, types)) + ") on commit drop")
            with db.cursor().copy(f"copy _ec ({', '.join(cols)}) from stdin") as cp:
                cp.set_types(types)
                for r in todo:
                    cp.write_row([r[c] for c in cols])
            sets = ", ".join(f"{c} = excluded.{c}" for c in cols if c not in ("business_id", "raw_key"))
            res = db.execute(f"""insert into public.email_checks as c ({', '.join(cols)}, is_current)
                                 select {', '.join(cols)}, true from _ec
                                 on conflict (business_id, raw_key) do update set
                                     prev_status = case when c.status is distinct from excluded.status
                                                          or c.score is distinct from excluded.score then c.status else c.prev_status end,
                                     prev_score = case when c.status is distinct from excluded.status
                                                         or c.score is distinct from excluded.score then c.score else c.prev_score end,
                                     is_current = true, {sets}
                                 returning (xmax = 0)""").fetchall()
            ins = sum(1 for (x,) in res if x)
            upd = len(res) - ins
        n_gone = db.execute("update public.email_checks set is_current = false where id = any(%s) and is_current",
                            (gone,)).rowcount if gone else 0
        n_best = 0
        if best_rows:
            bc = best_count_col(db)          # likely_good_count (email_check_6.sql) or its old name valid_emails
            db.execute("""create temp table _eb (business_id bigint, email text, status text, score smallint, emails smallint,
                              n_good smallint, reason text, dnc boolean, n_ver smallint, bmatch text, mscore smallint)
                          on commit drop""")
            with db.cursor().copy("copy _eb from stdin") as cp:
                cp.set_types(["int8", "text", "text", "int2", "int2", "int2", "text", "bool", "int2", "text", "int2"])
                for b in best_rows:
                    cp.write_row([b["business_id"], b["email"], b["status"], b["score"], b["emails"], b["likely_good_count"],
                                  b["reason"], b["do_not_contact"], b["verified_count"], b["business_match"], b["match_score"]])
            n_best = db.execute(f"""insert into public.email_best as e (business_id, email, status, score, emails, {bc},
                                       reason, do_not_contact, verified_count, business_match, match_score, checked_at)
                                   select business_id, email, status, score, emails, n_good, reason, dnc, n_ver, bmatch,
                                          mscore, %s from _eb
                                   on conflict (business_id) do update set email = excluded.email, status = excluded.status,
                                       score = excluded.score, emails = excluded.emails, {bc} = excluded.{bc},
                                       reason = excluded.reason, do_not_contact = excluded.do_not_contact,
                                       verified_count = excluded.verified_count, business_match = excluded.business_match,
                                       match_score = excluded.match_score, checked_at = excluded.checked_at""", (t,)).rowcount
    if upd + n_gone > 2000:
        db.execute("vacuum (analyze) public.email_checks")
    elif ins > 2000:
        db.execute("analyze public.email_checks")
    if n_best > 2000:
        db.execute("vacuum (analyze) public.email_best")
    if n_dom > 2000:
        db.execute("analyze public.email_domains")
    s1 = run_sql.size_mb(db)
    line = (f"email checks new {ins:,}, updated {upd:,}, no longer on the business {n_gone:,}; best email {n_best:,} "
            f"businesses; domains {n_dom:,}" + (f"; backup {os.path.basename(bak)}" if bak else ""))
    run_sql.log(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      email_validate.py: {line}; size {s0} -> {s1} MB")
    if not quiet:
        C.say(f"SAVED: {line}")
        C.say(f"database size {s0} MB -> {s1} MB (limit 400 MB)")
    return {"inserted": ins, "updated": upd, "gone": n_gone, "best_saved": n_best, "domains_saved": n_dom,
            "size_before": s0, "size_after": s1}


def save_domains(db, dom_rows):
    """DNS / mailbox answers into email_domains (inside the caller's transaction); returns rows written"""
    if not dom_rows:
        return 0
    db.execute("""create temp table _ed (domain text, dns_status text, mx_hosts text[], mx_provider text, has_a boolean,
                      dns_error text, dns_checked_at timestamptz, smtp_status text, smtp_note text,
                      smtp_checked_at timestamptz, dns_fail_runs smallint, dns_fail_since timestamptz) on commit drop""")
    with db.cursor().copy("copy _ed from stdin") as cp:
        cp.set_types(["text", "text", "text[]", "text", "bool", "text", "timestamptz", "text", "text", "timestamptz",
                      "int2", "timestamptz"])
        for r in dom_rows:
            cp.write_row(r)
    st = streak_cols(db)                 # the no-answer streak is saved once email_check_4.sql added its columns
    return db.execute(f"""insert into public.email_domains as d (domain, dns_status, mx_hosts, mx_provider, has_a,
                              dns_error, dns_checked_at, smtp_status, smtp_note, smtp_checked_at,
                              {"dns_fail_runs, dns_fail_since, " if st else ""}updated_at)
                          select domain, dns_status, mx_hosts, mx_provider, has_a, dns_error, dns_checked_at,
                                 smtp_status, smtp_note, smtp_checked_at, {"dns_fail_runs, dns_fail_since, " if st else ""}now() from _ed
                          on conflict (domain) do update set dns_status = excluded.dns_status,
                              mx_hosts = excluded.mx_hosts, mx_provider = excluded.mx_provider, has_a = excluded.has_a,
                              dns_error = excluded.dns_error, dns_checked_at = excluded.dns_checked_at,
                              smtp_status = excluded.smtp_status, smtp_note = excluded.smtp_note,
                              smtp_checked_at = excluded.smtp_checked_at,
                              {"dns_fail_runs = excluded.dns_fail_runs, dns_fail_since = excluded.dns_fail_since, " if st else ""}updated_at = now()""").rowcount


def domain_rows(cache, domains, doms):
    """domains whose DNS / mailbox answer is new or differs from what is saved"""
    out = []
    for d in sorted(domains):
        e = cache.get(d)
        if not e or not e.get("status"):
            continue
        old = db_entry(doms[d]) if d in doms else None
        runs, since = streak(e)
        if old and all((old.get(k) or "") == (e.get(k) or "") for k in ("status", "mx", "has_a", "error", "smtp", "smtp_note")) \
                and ts_of(old["at"]) == ts_of(e.get("at")) and ts_of(old["smtp_at"]) == ts_of(e.get("smtp_at")) \
                and int(doms[d].get("dns_fail_runs") or 0) == runs:
            continue
        out.append([d, e["status"], e.get("mx") or [], R.mx_provider(e.get("mx") or [], d), e.get("has_a"),
                    e.get("error") or "", ts_of(e.get("at")), e.get("smtp") or "", e.get("smtp_note") or "",
                    ts_of(e.get("smtp_at")), runs, since])
    return out


# ------------------------------------------------------------------------------------------------ main run
def check_emails(db, run, mode, level, apply, limit, quiet, report, env, have_tables, only_bids=None):
    """only_bids: check only these businesses (a verify job from the website); sharing is still judged on all"""
    ts = f"{dt.datetime.now():%Y%m%d_%H%M%S}"
    t0 = time.monotonic()
    run.update("reading emails", force=True)
    if have_tables and rules_ready(db):
        raise Halt(rules_ready(db))
    pairs, saved, doms, best_saved = read_data(db, have_tables)
    all_keys = {(p.bid, p.key) for p in pairs}
    all_bids = {p.bid for p in pairs}
    work = pairs
    if limit:
        keep = set(sorted(all_bids)[:limit])
        work = [p for p in pairs if p.bid in keep]
    if only_bids is not None:
        work = [p for p in work if p.bid in only_bids]
    run.counts = {"steps": R.step_tally((R.score(p.f, None)[2], True) for p in work)}   # before DNS: domain = waiting
    run.update("rules checked", force=True, save_counts=True, pairs_total=len(work), pairs_done=0)
    if not quiet:
        C.say(f"{'DRY RUN (nothing is saved)' if not apply else 'CHECK + SAVE'}   level {level}   mode {mode}   rules v{R.ALGO_VERSION}"
              + (f"   limit {limit} businesses" if limit else ""))
        C.say(f"read {len(pairs):,} emails of {len(all_bids):,} businesses"
              + (f"; saved results so far: {len(saved):,}" if have_tables else "; result tables not created yet"))

    cache = merge_cache(load_cache(), doms)
    needed = sorted({p.f.domain for p in work if p.f.domain and not p.f.hard})
    todo = []
    if level != "offline":
        if not D.SERVERS:
            raise Halt("no DNS server found on this PC: put EMAIL_DNS_SERVERS=1.1.1.1 in engine/.env")
        if mode == "all":
            todo = needed
        else:
            # never asked, or no answer last time (timeout / server failure) and its retry time has come: asked first
            new = [d for d in needed if not cache.get(d) or not cache[d].get("status")
                   or (cache[d]["status"] in NO_ANSWER and not is_fresh(cache[d]))]
            new_set = set(new)
            old = sorted((d for d in needed if d not in new_set and not is_fresh(cache.get(d))),
                         key=lambda d: cache[d].get("at") or "")
            todo = new + (old[:AUTO_REFRESH_MAX] if quiet else old)
    n_dns, dns_failed = (dns_phase(todo, cache, run, quiet) if todo else (0, 0))   # each domain once per run
    if not quiet and level != "offline" and not todo:
        C.say(f"DNS: all {len(needed):,} domains answered in the last {FRESH_DAYS} days (kept answers used)")
    smtp_now, level_used = {}, ("offline" if level == "offline" else "dns")
    if level == "smtp" and not STOP.is_set():
        smtp_now, level_used = smtp_phase(work, cache, saved, env, mode, run, quiet)

    run.update("scoring", force=True)
    rows = score_all(work, cache, saved, smtp_now)
    best_rows, best_of, gone = compare(rows, saved, best_saved, all_keys, all_bids)
    run.update("scored", force=True, pairs_done=len(rows))
    best_all = {}
    for r in rows:
        b = best_all.get(r["business_id"])
        if not b or best_key(r) > best_key(b):
            best_all[r["business_id"]] = r
    ch = Counter(r["_change"] for r in rows)
    run.counts = {"mode": mode, "level": level_used, "domains_looked_up": n_dns, "dns_failed": dns_failed,
                  "new": ch["new"], "changed": ch["changed"], "rechecked": ch["re-checked"], "same": ch["same"],
                  "no_longer_on_business": len(gone), "best_changed": len(best_rows),
                  "steps": R.step_tally((r["reasons"], True) for r in rows)}
    summary(rows, best_all, len({r["business_id"] for r in rows}), run.counts, quiet)
    run.update(save_counts=True)
    if not quiet:
        C.say(f"compared with saved results: new {ch['new']:,}, changed {ch['changed']:,}, re-checked {ch['re-checked']:,}, "
              f"same {ch['same']:,}, email no longer on the business {len(gone):,}")
    if report:
        path = write_report(rows, {(p.bid, p.key): p for p in work}, best_of, ts)
        C.say(f"report: {os.path.relpath(path, C.ROOT)}")
    saved_info = {}
    if apply:
        dom_rows = domain_rows(cache, needed, doms)
        if not any(r["_change"] != "same" for r in rows) and not gone and not best_rows and not dom_rows:
            if not quiet:
                C.say("nothing to save: every result is the same as the saved one")
        else:
            saved_info = save(db, run, rows, dom_rows, gone, best_rows, saved, best_saved, ts, quiet)
        run.counts.update(saved_info)
    elif not quiet:
        C.say("DRY RUN: nothing written to the database. Save with:  python email_validate.py --apply")
    if quiet:
        st = Counter(r["status"] for r in rows if r["_change"] in ("new", "changed"))
        n = ch["new"] + ch["changed"]
        print(f"email check: {n:,} new/changed emails (verified {st['verified']:,}, unverified {st['unverified']:,}, "
              f"risky {st['risky']:,}, invalid {st['invalid']:,}, unknown {st['unknown']:,}) of {len(rows):,}; {n_dns:,} domains looked up"
              + (f"; database {saved_info['size_after']} MB" if saved_info else "") + (" (stopped early)" if STOP.is_set() else ""))
    elif not quiet:
        C.say(f"time: {secs(time.monotonic() - t0)}" + ("   (stopped early: the rest stays 'unknown', run again to finish)" if STOP.is_set() else ""))


# ------------------------------------------------------------------------------------------------ verify jobs (website)
def look_up(todo, cache, run, quiet):
    """DNS for these domains, each once (no answer = unknown, asked again after NO_ANSWER_RETRY_HOURS)"""
    if todo:
        dns_phase(todo, cache, run, quiet)


def run_emails_job(db, run, env):
    """a typed email or a pasted / uploaded list: each email on its own (business=False), or with the business match
    when the row came with a company name / website. Our own mailbox check (SMTP) runs too when it is switched on
    (EMAIL_SMTP_CHECK=on, port 25 open). Results go to email_verify_items."""
    from psycopg.rows import dict_row
    items = db.cursor(row_factory=dict_row).execute(
        "select id, email_raw, company, website, status from public.email_verify_items where job_id = %s order by pos",
        (run.id,)).fetchall()
    todo = [it for it in items if it["status"] == "pending"]          # after a restart: only what is not done yet
    total, done = len(items), len(items) - len(todo)
    run.update(f"checking {len(todo):,} emails", force=True, pairs_total=total, pairs_done=done)
    facts = []
    for it in todo:
        site = R.own_site(it["website"], "") if it["website"] else ""
        facts.append((it, R.analyse(it["email_raw"], site, it["company"])))
    events = read_events(db)
    ev_of = lambda it, f: tuple(sorted(events.get(f.email or R.clean(it["email_raw"])[0], ())))
    live = {}                                                          # item id -> (reasons, business): the step tally
    for it, f in facts:
        biz = bool(it["company"] or it["website"])
        live[it["id"]] = (R.score(f, None, business=biz, published=False, events=ev_of(it, f))[2], biz)
    stc = Counter()                                                    # verified / unverified / ... so far (shown live)
    run.counts = {"emails": total, "steps": R.step_tally(live.values())}
    run.update(save_counts=True)
    needed = sorted({f.domain for _, f in facts if f.domain and not f.hard})
    cache, doms = load_cache(), {}
    if needed:
        cur = db.cursor(row_factory=dict_row)
        doms = {r["domain"]: r for r in cur.execute(domain_select(db, " where domain = any(%s)"), (needed,))}
        merge_cache(cache, doms)
        # someone is waiting for this answer: a domain that gave no DNS answer last time is asked again now
        # (the 12-hour wait is for the automatic checks only)
        look_up([d for d in needed if not is_fresh(cache.get(d)) or (cache.get(d) or {}).get("status") in NO_ANSWER],
                cache, run, quiet=True)
    smtp, ident = {}, (smtp_ready(env) if smtp_on(env) and not STOP.is_set() else None)
    if ident:
        by_dom = defaultdict(set)
        for _, f in facts:
            if f.email and not f.hard and (cache.get(f.domain) or {}).get("status") == "ok":
                by_dom[f.domain].add(f.email)
        smtp = smtp_probe(by_dom, cache, ident, run, quiet=True)
    indb = {}                                                          # the same address on businesses in the database
    emails = sorted({f.email for _, f in facts if f.email})
    if emails:
        for em, n, note in db.execute("""select c.email, count(*)::int,
                                                string_agg(coalesce(nullif(b.name, ''), '#' || c.business_id) || ' (' || c.status || ' ' || c.score || ')',
                                                           '; ' order by c.score desc)
                                         from public.email_checks c join public.businesses b on b.id = c.business_id
                                         where c.is_current and c.email = any(%s) group by c.email""", (emails,)).fetchall():
            indb[em] = (n, (note or "")[:300])
    t, out = now(), []

    def flush():
        nonlocal done
        if out:
            with db.transaction():
                db.cursor().executemany("""update public.email_verify_items set status = %s, score = %s, reasons = %s, kind = %s,
                                               is_free = %s, suggestion = %s, email = %s, domain = %s, dns_status = %s,
                                               mx_provider = %s, in_db = %s, in_db_note = %s, smtp_result = %s,
                                               match_score = %s, business_match = %s, checked_at = %s where id = %s""", out)
            done += len(out)
            out.clear()
            run.counts.update(stc, steps=R.step_tally(live.values()))
            run.update(f"checked {done:,} of {total:,} emails", save_counts=True, pairs_done=done)
    for it, f in facts:
        if STOP.is_set():
            break
        d = cache.get(f.domain) if f.domain and not f.hard else None
        dns = dns_of(d)
        biz = bool(it["company"] or it["website"])
        sm = smtp.get(f.email, ("", None))[0] if f.email else ""
        st, pts, why = R.score(f, dns, sm, business=biz, published=False, events=ev_of(it, f))
        m_pts, m_lab, _ = R.match_for(f, st, biz)
        live[it["id"]] = (why, biz)
        stc[st] += 1
        n, note = indb.get(f.email, (0, ""))
        out.append((st, pts, why, f.kind, f.free, f.suggestion, f.email or "", f.domain or "", d["status"] if d else "",
                    R.mx_provider(d.get("mx") or [], f.domain) if d else "", n, note, sm, m_pts, m_lab, t, it["id"]))
        if len(out) >= 200:
            flush()
    flush()
    dom_rows = domain_rows(cache, needed, doms)
    if dom_rows:
        with db.transaction():
            save_domains(db, dom_rows)
    save_cache(cache)
    run.counts = {k: v for k, v in db.execute("select status, count(*)::int from public.email_verify_items where job_id = %s "
                                              "group by status", (run.id,)).fetchall()}
    run.counts["emails"] = total
    run.counts["steps"] = R.step_tally((r, b) for r, b in db.execute(
        "select reasons, (company <> '' or website <> '') from public.email_verify_items where job_id = %s and status <> 'pending'",
        (run.id,)).fetchall())
    run.update(force=True, save_counts=True, pairs_done=done)
    return f"{done:,} of {total:,} emails checked: " + ", ".join(f"{k} {v:,}" for k, v in sorted(run.counts.items())
                                                       if k != "emails" and isinstance(v, int))


def run_job(db, run, job, env):
    """one verify job, start to finish (its row says done / stopped / failed and why)"""
    jid, kind, label, bids = job
    STOP.clear()
    status, err, line = "failed", "", ""
    t0 = time.monotonic()
    C.say(f"{dt.datetime.now():%H:%M:%S} JOB #{jid} ({kind}): {label}")
    try:
        if run_sql.size_mb(db) > SIZE_GUARD_MB:
            raise Halt(f"database is above {SIZE_GUARD_MB} MB: too close to the 400 MB limit, nothing checked")
        if rules_ready(db):
            raise Halt(rules_ready(db))
        if kind == "emails":
            line = run_emails_job(db, run, env)
        else:
            if not D.SERVERS:
                raise Halt("no DNS server found on this PC: put EMAIL_DNS_SERVERS=1.1.1.1 in engine/.env")
            run.update("reading emails", force=True)
            check_emails(db, run, "all", "smtp" if smtp_on(env) else "dns", True, 0, quiet=True, report=False, env=env,
                         have_tables=True, only_bids=set(bids or []))
            c = run.counts
            line = f"{c.get('pairs', 0):,} emails of {len(bids or []):,} companies: " + \
                ", ".join(f"{k} {c.get(k, 0):,}" for k in R.STATUSES)
        status = "stopped" if STOP.is_set() else "done"
    except Halt as e:
        err = str(e)
    except Exception as e:  # noqa: BLE001  (one bad job must not stop the email checker)
        err = f"{type(e).__name__}: {e}"
        C.say(C.redact(traceback.format_exc())[-1500:])
    finally:
        try:
            run.finish(status, err)
        except Exception as e:  # noqa: BLE001
            C.say(f"(could not update job #{jid}: {C.redact(e)})")
    C.say(f"{dt.datetime.now():%H:%M:%S}   job #{jid} {status} in {secs(time.monotonic() - t0)}" +
          (f": {line}" if line else "") + (f": {C.redact(err)}" if err else ""))
    return status


class Beat:
    """the email checker's heartbeat, every BEAT_EVERY seconds from its own thread (own database connection)"""

    def __init__(self, env=None):
        self.name = CHECKER
        self.state, self.message, self.alive = "idle", "starting", True
        self.ip = None                     # (status, words, host) of the last IP self test, written with the next beat
        self.mode = smtp_mode(env or {})
        self.db = run_sql.connect()
        self.ip_cols = bool(self.db.execute("""select count(*) = 4 from information_schema.columns where table_schema = 'public'
                                               and table_name = 'email_checker_heartbeat'
                                               and column_name in ('ip_status', 'ip_note', 'ip_checked_at', 'smtp_mode')""").fetchone()[0])
        self.db.execute("""insert into public.email_checker_heartbeat (name, last_seen, state, message, started_at)
                           values (%s, now(), 'idle', 'started', now())
                           on conflict (name) do update set last_seen = now(), state = 'idle', message = 'started',
                               started_at = now()""", (self.name,))
        threading.Thread(target=self._loop, daemon=True).start()

    def set(self, state, message):
        self.state, self.message = state, message[:300]

    def write(self):
        self.db.execute("update public.email_checker_heartbeat set last_seen = now(), state = %s, message = %s where name = %s",
                        (self.state, self.message, self.name))
        if self.ip_cols:
            if self.ip:
                st, words, host = self.ip
                self.db.execute("""update public.email_checker_heartbeat set ip_status = %s, ip_note = %s, ip_checked_at = now(),
                                       smtp_mode = %s where name = %s""",
                                (st, (f"{host}: {words}" if host else words)[:300], self.mode[:300], self.name))
                self.ip = None
            else:
                self.db.execute("update public.email_checker_heartbeat set smtp_mode = %s where name = %s and smtp_mode <> %s",
                                (self.mode[:300], self.name, self.mode[:300]))
        breaker_save(self.db)

    def _loop(self):
        while self.alive:
            time.sleep(BEAT_EVERY)
            try:
                self.write()
            except Exception as e:  # noqa: BLE001  (network trouble: next beat)
                C.say(f"(heartbeat failed: {C.redact(e)[:150]})")
                try:
                    self.db = run_sql.connect()
                except Exception:  # noqa: BLE001
                    pass

    def stop(self):
        self.alive = False
        try:
            self.state, self.message = "stopped", "email checker stopped"
            self.write()
        except Exception:  # noqa: BLE001
            pass

    def pause(self):
        """--for (cron): the run ends, the next one starts within a minute: last beat as 'idle', not 'stopped', so the
        website keeps showing the checker online"""
        self.alive = False
        try:
            self.set("idle", "waiting for email checks")
            self.write()
        except Exception:  # noqa: BLE001
            pass


def full_check(db, run, mode, level, env):
    """a full check (requested on the website, or the 5-minute look for new emails) inside the email checker"""
    STOP.clear()
    status, err = "failed", ""
    try:
        level = "smtp" if level == "dns" and smtp_bulk(env) else level    # EMAIL_SMTP_BULK=on: every check asks the mailbox
        check_emails(db, run, mode, level, True, 0, quiet=True, report=False, env=env, have_tables=True)
        status = "stopped" if STOP.is_set() else "done"
    except Halt as e:
        err = str(e)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        C.say(C.redact(traceback.format_exc())[-1500:])
    finally:
        try:
            run.finish(status, err)
        except Exception as e:  # noqa: BLE001
            C.say(f"(could not update check #{run.id}: {C.redact(e)})")
    if err:
        C.say(f"   check #{run.id} {status}: {C.redact(err)}")


def ip_test_into(beat, env):
    """the IP self test for the email checker (own thread); the next heartbeat writes its answer"""
    try:
        st, words, host = ip_self_test(env)
    except Exception as e:  # noqa: BLE001
        st, words, host = "unknown", f"{type(e).__name__}: {e}"[:300], ""
    C.say(f"{dt.datetime.now():%H:%M:%S} IP self test: {st}" + (f" ({host}: {words})" if host or words else ""))
    beat.ip = (st, words, host)


def serve(env, for_seconds=0):
    """the EMAIL CHECKER: website jobs within seconds, full checks requested on the website, and every 5 minutes the
    emails nobody checked yet (new Google / Overture rows). Ctrl+C stops it.
    for_seconds (--for, a server's cron runs it every minute): stop after that many seconds, between two jobs. The times
    of the last IP self test and the last look for new emails are kept in engine/state/serve_times.json, so a run every
    minute does not repeat them every minute; the last heartbeat stays 'idle' (the next run follows within a minute)."""
    daily = daily_refresh_on(env)
    C.say(f"{dt.datetime.now():%H:%M:%S} email checker started: looks for work every {SERVE_POLL:g} s, for new emails every "
          f"{AUTO_EVERY // 60} min; daily refresh {'ON' if daily else 'OFF'} (EMAIL_DAILY_REFRESH in engine/.env)." +
          (f" Stops after {for_seconds} s (--for)." if for_seconds else " Ctrl+C to stop."))
    db, beat, last_auto, waited, ready = None, None, 0.0, False, False
    last_ip = -IP_TEST_HOURS * 3600.0
    started = time.monotonic()
    if for_seconds:                        # monotonic times from the wall-clock times the last runs saved
        saved = C.load_state("serve_times.json", {}) or {}
        ago = lambda k: time.time() - float(saved.get(k, 0) or 0)       # noqa: E731
        last_ip, last_auto = started - ago("ip"), started - ago("auto")
    keep = lambda: C.save_state("serve_times.json", {                   # noqa: E731
        "ip": time.time() - (time.monotonic() - last_ip), "auto": time.time() - (time.monotonic() - last_auto)})
    try:
        while not INTERRUPTED.is_set():
            if for_seconds and time.monotonic() - started >= for_seconds:
                break
            try:
                if db is None:
                    db, ready = run_sql.connect(), False
                    miss = tables_missing(db) + [t for t in VERIFY_TABLES if t not in {
                        r[0] for r in db.execute("select table_name from information_schema.tables where table_schema = 'public' "
                                                 "and table_name = any(%s)", (list(VERIFY_TABLES),)).fetchall()}]
                    if miss:
                        if not waited:
                            C.say(f"tables missing ({', '.join(miss)}): run engine/sql/email_check_1.sql and email_check_2.sql. "
                                  "Trying again every minute ...")
                            waited = True
                        db.close()
                        db = None
                        time.sleep(60)
                        continue
                    if beat is None:
                        beat = Beat(env)
                        breaker_load(db)
                not_ready = "" if ready else rules_ready(db)    # asked until it is ready, then not again
                ready = not not_ready
                if not_ready:                       # jobs stay waiting until the SQL is run (nothing fails)
                    if not waited:
                        C.say(f"{not_ready}. Checking again every minute (jobs keep waiting) ...")
                        waited = True
                    beat.set("idle", not_ready)
                    time.sleep(60)
                    continue
                beat.set("idle", "waiting for email checks")
                if smtp_on(env) and env.get("EMAIL_CHECK_HELO") and env.get("EMAIL_CHECK_FROM") and \
                        time.monotonic() - last_ip >= IP_TEST_HOURS * 3600:
                    last_ip = time.monotonic()
                    if for_seconds:                 # a short run: test now, so the answer is written before it ends
                        keep()
                        ip_test_into(beat, env)
                    else:
                        threading.Thread(target=ip_test_into, args=(beat, env), daemon=True).start()
                run = JobRun(db)
                job = run.claim_next()
                if job:
                    beat.set("working", f"job #{job[0]}: {job[2]}")
                    run_job(db, run, job, env)
                    continue
                queued = db.execute("select id from public.email_check_runs where status = 'queued' order by id limit 1").fetchone()
                if queued:
                    run = Run(db)
                    row = run.claim(queued[0])
                    if row:
                        beat.set("working", f"full check #{queued[0]}")
                        C.say(f"{dt.datetime.now():%H:%M:%S} CHECK #{queued[0]} (requested on the website): mode {row[0]}, level {row[1]}")
                        full_check(db, run, row[0], row[1], env)
                    continue
                if time.monotonic() - last_auto >= AUTO_EVERY:
                    last_auto = time.monotonic()
                    if for_seconds:
                        keep()
                    never = db.execute("select never_checked from public.email_check_progress").fetchone()[0]
                    # once a day, even without new emails: domains older than 30 days (at most AUTO_REFRESH_MAX) and the
                    # ones that gave no DNS answer (their 12 hours are over). Same "new" check as above, so one run does both
                    refresh = not never and daily and daily_refresh_due(db)
                    if never or refresh:
                        run = Run(db)
                        if not run.start("worker", "new", "dns"):
                            what = f"checking {never:,} new emails" if never else "daily refresh: old and unanswered domains"
                            beat.set("working", what)
                            C.say(f"{dt.datetime.now():%H:%M:%S} " + (f"NEW EMAILS: {never:,} never checked" if never else
                                  f"DAILY REFRESH: domains older than {FRESH_DAYS} days (at most {AUTO_REFRESH_MAX:,}) and no-answer domains"))
                            full_check(db, run, "new", "dns", env)
                            continue
                time.sleep(SERVE_POLL)
            except KeyboardInterrupt:
                INTERRUPTED.set()
            except Exception as e:  # noqa: BLE001  (network trouble: connect again and go on)
                C.say(f"{dt.datetime.now():%H:%M:%S} problem: {C.redact(e)[:300]} (trying again in 15 s)")
                try:
                    if db is not None:
                        db.close()
                except Exception:  # noqa: BLE001
                    pass
                db = None
                try:
                    time.sleep(15)
                except KeyboardInterrupt:
                    INTERRUPTED.set()
    finally:
        if beat:
            beat.pause() if for_seconds and not INTERRUPTED.is_set() else beat.stop()
        C.say(f"{dt.datetime.now():%H:%M:%S} email checker " + ("run ended (--for)" if for_seconds else "stopped"))
    return 0


# ------------------------------------------------------------------------------------------------ --check
def setup_check(env):
    C.say("EMAIL CHECK SETUP (changes nothing)")
    C.say(f"DNS servers: {', '.join(D.SERVERS) or 'NONE FOUND'}  "
          f"({'engine/.env EMAIL_DNS_SERVERS' if env.get('EMAIL_DNS_SERVERS') else 'from the Windows network settings'})")
    for dom, want in (("gmail.com", "ok"), ("example.com", "null_mx"), ("no-such-domain-xk29q.com.au", "nxdomain")):
        t = time.monotonic()
        try:
            got = D.mail_info(dom)["status"]
            C.say(f"  {dom:30} {got:9} {'as expected' if got == want else 'UNEXPECTED (expected ' + want + ')'}  {time.monotonic() - t:.2f} s")
        except D.DnsError as e:
            C.say(f"  {dom:30} ERROR {e}")
    port = int(env.get("EMAIL_CHECK_PORT", "25") or 25)
    if smtp_relay(env):
        C.say(f"port {port}: this PC does not use it, the relay host {smtp_relay(env)} talks to the mail servers (see the self test)")
    else:
        open25 = S.port25_open("gmail-smtp-in.l.google.com", port=port)
        C.say(f"port {port} (only for the mailbox check): {'open (Gmail greeted us)' if open25 else 'no greeting from Gmail right now (blocked or unstable): mailbox questions get no_connect and the breaker pauses the server; those emails stay unknown, never invalid'}")
    helo, sender = env.get("EMAIL_CHECK_HELO", ""), env.get("EMAIL_CHECK_FROM", "")
    if helo and sender and smtp_relay(env):
        helo = (env.get("EMAIL_SMTP_RELAY_HELO") or smtp_relay(env)).strip()     # what the relay host says (HELO)
    C.say(f"mailbox check identity: {f'{helo} / {sender}' if helo and sender else 'not set (only needed for --level smtp)'}")
    C.say(f"own SMTP mailbox check: {smtp_mode(env)}")
    if smtp_ready(env):
        st, words, host = ip_self_test(env)
        C.say(f"IP self test (RCPT TO our own address at our own mail server): {st}" + (f"  {host}: {words}" if host or words else ""))
        if st == "blocked":
            C.say("   -> this IP is refused (a blocklist). Mailbox answers of such servers are not trusted: their emails stay "
                  "unknown, never invalid. A server with a clean IP and reverse DNS fixes it (see docs/FINAL_STATUS.md)")
    db = run_sql.connect()
    breaker_save(db)                       # what the self test found out
    if _has_table(db, "email_smtp_hosts"):
        for host, state, reason, until, text in db.execute(
                """select host, state, reason, paused_until, last_text from public.email_smtp_hosts
                   where checker = %s and state <> 'ok' order by updated_at desc limit 10""", (CHECKER,)).fetchall():
            C.say(f"  mail server {host}: {state} ({reason})" + (f" until {until:%Y-%m-%d %H:%M} UTC" if until else "") +
                  f"  {text[:120]}")
    miss = tables_missing(db)
    C.say(f"tables: {'all there' if not miss else 'MISSING ' + ', '.join(miss) + ' -> run engine/sql/email_check_1.sql (a dry run works without them)'}")
    n_biz, n_pairs = db.execute("""select count(distinct b.id), count(*) from (
                                       select distinct b.id, lower(btrim(e.v)) k from public.businesses b
                                       cross join lateral unnest(array_prepend(b.email, coalesce(b.emails, '{}'::text[]))) e(v)
                                       where b.merged_into_id is null and e.v is not null and btrim(e.v) <> '') b""").fetchone()
    C.say(f"emails to check: {n_pairs:,} (businesses with an email: {n_biz:,})")
    if not miss:
        p = db.execute("select pairs_total, pairs_done, never_checked, needs_retry, old_version from public.email_check_progress").fetchone()
        C.say(f"progress: done {p[1]:,} of {p[0]:,} ({pct(p[1], p[0])}), never checked {p[2]:,}, to retry {p[3]:,}, older rules {p[4]:,}")
        act = db.execute("select id, status, step from public.email_check_runs where status in ('queued', 'running')").fetchone()
        if act:
            C.say(f"check #{act[0]} is {act[1]}: {act[2]}")
    C.say(f"DNS answers kept on this PC: {len(load_cache()):,}")
    C.say(f"database size: {run_sql.size_mb(db)} MB (limit 400 MB)")


def main():
    ap = argparse.ArgumentParser(description="email check (dry run unless --apply / --auto / --run)")
    ap.add_argument("--check", action="store_true", help="setup check only")
    ap.add_argument("--apply", action="store_true", help="save the results")
    ap.add_argument("--all", action="store_true", help="look every domain up again now")
    ap.add_argument("--auto", action="store_true", help="for the worker: save, one line of output")
    ap.add_argument("--run", type=int, help="run a check requested on the website")
    ap.add_argument("--level", choices=("offline", "dns", "smtp"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--serve", action="store_true", help="the email checker: run website jobs until Ctrl+C")
    ap.add_argument("--for", dest="for_seconds", type=int, default=0, metavar="SECONDS",
                    help="with --serve: stop after that many seconds (a server's cron starts it every minute)")
    ap.add_argument("--job", type=int, help="run verify job N from the website once")
    a = ap.parse_args()
    C.utf8_console()
    env = env_email()
    if env.get("EMAIL_DNS_SERVERS"):
        D.SERVERS = [s.strip() for s in re.split(r"[,; ]+", env["EMAIL_DNS_SERVERS"]) if s.strip()]
    if a.check:
        return setup_check(env)
    if a.serve:
        return serve(env, a.for_seconds)
    db = run_sql.connect()
    if a.job is not None:
        run = JobRun(db)
        job = run.claim_next(a.job)
        if not job:
            st = db.execute("select status from public.email_verify_jobs where id = %s", (a.job,)).fetchone()
            C.stop(f"job #{a.job} is not waiting to start ({'status ' + st[0] if st else 'not found'})")
        return 0 if run_job(db, run, job, env) in ("done", "stopped") else 1
    miss = tables_missing(db)
    apply = a.apply or a.auto or a.run is not None
    mode, level = ("all" if a.all else "new"), (a.level or "dns")
    run = Run(db) if apply else NoRun()
    if apply and miss:
        if a.auto:
            print("email check: skipped (tables not created yet: engine/sql/email_check_1.sql)")
            return 0
        C.stop(f"tables missing ({', '.join(miss)}): run engine/sql/email_check_1.sql first (a dry run works without them)")
    if a.run is not None:
        row = run.claim(a.run)
        if not row:
            st = db.execute("select status from public.email_check_runs where id = %s", (a.run,)).fetchone()
            C.stop(f"check #{a.run} is not waiting to start ({'status ' + st[0] if st else 'not found'})")
        mode, level = row
    elif apply:
        act = run.start("worker" if a.auto else "cli", mode, level)
        if act:
            if a.auto:
                print(f"email check: skipped (check #{act[0]} is {act[1]})")
                return 0
            if act[1] == "queued":
                C.stop(f"check #{act[0]} was requested on the website and waits for the worker. Run it here with:  "
                       f"python email_validate.py --run {act[0]}")
            C.stop(f"check #{act[0]} is already running (see Admin > Email check)")
    status, err = "failed", ""
    try:
        check_emails(db, run, mode, level, apply, a.limit, quiet=a.auto, report=not (a.auto or a.run is not None),
                     env=env, have_tables=not miss)
        status = "stopped" if STOP.is_set() else "done"
    except Halt as e:
        err = str(e)
        C.stop(err)
    except KeyboardInterrupt:
        status, err = "stopped", "stopped with Ctrl+C before anything was saved"
        C.stop(err)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        raise
    finally:
        try:
            run.finish(status, err)
        except Exception as e:  # noqa: BLE001
            C.say(f"(could not update the progress row: {C.redact(e)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
