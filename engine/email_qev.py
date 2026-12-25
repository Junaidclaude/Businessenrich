"""
MAILBOX CHECK with the QuickEmailVerification API (QEV): does this exact mailbox exist?

Order (email_validate.py does this by itself after every saved email check):
  1. the free checks first (format, typo, blocklist, DNS / MX ...: email_rules.py)
  2. only emails that came out likely_good or deliverable_unverified go into the QUEUE (table email_api_checks),
     best first (higher score, the main email of a business +20)
  3. at most EMAIL_QEV_DAILY calls a UTC day (default 100 = the free plan); the rest waits in the queue
  4. every answer is CACHED in email_api_checks: an address is not asked again for 180 days (unknown: 7 days)
  5. what the answer does (email_rules.score):
        valid + not accept-all -> mailbox_ok (+15, lifts the free-mail / typed caps)
        valid + accept-all     -> catch_all (-5, the caps STAY: a catch-all server says yes to every address)
        disposable = true      -> status invalid (reason disposable: a throw-away / temp mail service)
        invalid                -> rejected = status invalid (reason mailbox_not_found)
        unknown / error        -> the old status stays

Settings in engine/.env (the key is never printed or saved anywhere else):
    EMAIL_QEV_KEY=your-api-key
    EMAIL_QEV=on                 on (default when a key is set) | off
    EMAIL_QEV_DAILY=100          calls per UTC day

    python email_qev.py --check            key set? calls today, queue size, cached answers (changes nothing)
    python email_qev.py --test EMAIL       ONE call to the free SANDBOX (no credit used), shows the answer
                                           (sandbox answers depend on the name: valid@x.com, rejected-email@x.com,
                                           accept-all@x.com, timeout@x.com, low-credit@x.com ...)
    python email_qev.py --run [--max N]    check queued emails now (at most what is left of today's limit);
                                           the next email check (email_validate.py) uses the answers
"""
import argparse
import datetime as dt
import os
import sys
import time

import requests

import common as C

PROVIDER = "quickemailverification"
API = "https://api.quickemailverification.com/v1/verify"
SANDBOX = API + "/sandbox"
CACHE_DAYS = 180              # a valid / invalid answer is used this long, then the address may be queued again
UNKNOWN_RETRY_DAYS = 7        # an unknown answer (free) or a given-up error: queued again after this
MAX_TRIES = 3                 # network / server errors in a row before an address is set aside (state error)
PAUSE = 0.4                   # seconds between calls
TIMEOUT = 40                  # QEV talks to the mail server itself: answers can take a while
QUEUE_STATUSES = ("likely_good", "deliverable_unverified")


class Stop(Exception):
    """stop calling the API in this run (bad key, no credit, rate limit): the reason is the message"""


def read_env():
    """EMAIL_QEV* settings from engine/.env (nothing else is read here)"""
    vals = {}
    if os.path.exists(C.ENV_FILE):
        with open(C.ENV_FILE, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip().startswith("EMAIL_QEV"):
                        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def settings(env=None):
    """(key, on, daily) from engine/.env"""
    env = env if env is not None else read_env()
    key = (env.get("EMAIL_QEV_KEY") or "").strip()
    secret = getattr(getattr(C, "L", None), "_SECRET", None)
    if key and isinstance(secret, list) and key not in secret:
        secret.append(key)                 # so C.redact() blanks it out of any error text
    on = (env.get("EMAIL_QEV") or ("on" if key else "off")).strip().lower() not in ("off", "0", "no", "false")
    try:
        daily = max(0, int(env.get("EMAIL_QEV_DAILY") or 100))
    except ValueError:
        daily = 100
    return key, bool(key) and on, daily


def ready(db):
    """True once engine/sql/email_check_7.sql made the tables"""
    return bool(db.execute("select to_regclass('public.email_api_checks')").fetchone()[0])


def _bool(v):
    if isinstance(v, bool):
        return v
    if v is None or v == "":
        return None
    return str(v).strip().lower() in ("true", "1", "yes")


def _hide(text, key):
    """an error text without the key (requests puts the whole URL, key included, into its errors)"""
    text = str(text)
    return text.replace(key, "***") if key else text


def today():
    return dt.datetime.now(dt.timezone.utc).date()


# ------------------------------------------------------------------------------------------------ what the rules see
def verdict(result, accept_all, disposable=False):
    """API answer -> the smtp value email_rules.score understands (disposable: a throw-away service = invalid)"""
    if disposable:
        return "disposable"
    if result == "invalid":
        return "rejected"
    if result == "valid":
        return "catch_all" if accept_all else "accepted"
    return "unknown"


def results(db):
    """{email: (smtp value, checked_at)} of every answered address (the newest answer; unknown included: it keeps the
    old status). {} until email_check_7.sql has run."""
    if not ready(db):
        return {}
    out = {}
    for em, res, acc, disp, at in db.execute("""select email, result, accept_all, disposable, checked_at
                                                from public.email_api_checks where state = 'done' and result <> ''""").fetchall():
        out[em] = (verdict(res, acc, disp), at)
    return out


# ------------------------------------------------------------------------------------------------ queue
def enqueue(db, items):
    """items: [(email, priority)] (likely_good / deliverable_unverified after the free checks). New addresses are
    queued; an answered one only again after CACHE_DAYS (unknown or error: after UNKNOWN_RETRY_DAYS). Returns how many
    rows were added or queued again."""
    best = {}
    for em, pr in items:
        em = (em or "").strip().lower()
        if "@" in em:
            best[em] = max(best.get(em, -999), int(pr))
    if not best:
        return 0
    with db.transaction():
        db.execute("drop table if exists pg_temp._q")
        db.execute("create temp table _q (email text, priority smallint) on commit drop")
        with db.cursor().copy("copy _q (email, priority) from stdin") as cp:
            for em, pr in best.items():
                cp.write_row([em, max(-32000, min(32000, pr))])
        n = db.execute(f"""
            insert into public.email_api_checks as a (email, priority)
            select email, priority from _q
            on conflict (email) do update set
                priority = excluded.priority,
                state = 'queued',
                tries = case when a.state = 'queued' then a.tries else 0 end,
                queued_at = case when a.state = 'queued' then a.queued_at else now() end
            where (a.state = 'queued' and a.priority <> excluded.priority)
               or (a.state = 'done' and a.result in ('', 'unknown') and a.checked_at < now() - interval '{UNKNOWN_RETRY_DAYS} days')
               or (a.state = 'done' and a.checked_at < now() - interval '{CACHE_DAYS} days')
               or (a.state = 'error' and coalesce(a.checked_at, a.queued_at) < now() - interval '{UNKNOWN_RETRY_DAYS} days')
        """).rowcount
    return n


def usage(db, day=None):
    """(calls, charged, credits_left, last_error) of a UTC day"""
    r = db.execute("select calls, charged, credits_left, last_error from public.email_api_usage where day = %s and provider = %s",
                   (day or today(), PROVIDER)).fetchone()
    return tuple(r) if r else (0, 0, None, "")


def _count(db, charged, credits, error=None, calls=1, set_calls=None):
    db.execute("""insert into public.email_api_usage as u (day, provider, calls, charged, credits_left, last_error)
                  values (%(d)s, %(p)s, %(c)s, %(ch)s, %(cr)s, coalesce(%(e)s, ''))
                  on conflict (day, provider) do update set
                      calls = coalesce(%(sc)s, u.calls + excluded.calls),
                      charged = u.charged + excluded.charged,
                      credits_left = coalesce(excluded.credits_left, u.credits_left),
                      last_error = coalesce(%(e)s, u.last_error),
                      updated_at = now()""",
               {"d": today(), "p": PROVIDER, "c": calls if set_calls is None else set_calls, "ch": charged,
                "cr": credits, "e": error, "sc": set_calls})


def left_today(db, daily):
    calls, _, credits, _ = usage(db)
    left = daily - calls
    if credits is not None:
        left = min(left, credits)
    return max(0, left)


def queue_size(db):
    return db.execute("select count(*) from public.email_api_checks where state = 'queued'").fetchone()[0]


# ------------------------------------------------------------------------------------------------ the API call
def call(email, key, sandbox=False):
    """one call -> (body dict, credits_left or None). Raises Stop for answers that end the run."""
    try:
        r = requests.get(SANDBOX if sandbox else API, params={"apikey": key, "email": email}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise IOError(_hide(f"{type(e).__name__}: {e}", key)) from None
    credits = r.headers.get("X-QEV-Remaining-Credits")
    credits = int(credits) if credits and credits.strip().lstrip("-").isdigit() else None
    try:
        body = r.json()
    except ValueError:
        body = {}
    msg = _hide(body.get("message") or r.text[:200], key)
    if r.status_code == 401:
        raise Stop(f"the API key is not accepted (401): check EMAIL_QEV_KEY in engine/.env ({msg})")
    if r.status_code == 403:
        raise Stop(f"the QEV account is disabled or this IP is not allowed (403): {msg}")
    if r.status_code == 402 or (_bool(body.get("success")) is False and "credit" in msg.lower()):
        raise Stop(f"no credit left today (402): {msg}")
    if r.status_code == 429:
        raise Stop(f"too many requests (429): try again later. {msg}")
    if r.status_code >= 500 or r.status_code != 200:
        raise IOError(f"HTTP {r.status_code}: {msg}")
    if _bool(body.get("success")) is False:
        raise IOError(f"API said no: {msg}")
    return body, credits


def process(db, env=None, max_calls=None, say=print):
    """check queued addresses (best first) within today's limit. Returns {checked, valid, invalid, unknown, errors,
    left_today, queue, stopped}"""
    key, on, daily = settings(env)
    out = {"checked": 0, "valid": 0, "invalid": 0, "unknown": 0, "errors": 0, "stopped": ""}
    if not on or not ready(db):
        out["stopped"] = "off" if not on else "tables missing: run engine/sql/email_check_7.sql"
        return out
    left = left_today(db, daily)
    if max_calls is not None:
        left = min(left, max_calls)
    todo = [r[0] for r in db.execute("""select email from public.email_api_checks where state = 'queued'
                                        order by priority desc, queued_at limit %s""", (left,)).fetchall()] if left else []
    for i, em in enumerate(todo):
        if i:
            time.sleep(PAUSE)
        try:
            body, credits = call(em, key)
        except Stop as e:
            # no credit: no more calls today; bad key / disabled / rate limit: stop this run
            _count(db, 0, 0 if "402" in str(e) else None, error=str(e)[:300], calls=0,
                   set_calls=daily if "402" in str(e) else None)
            out["stopped"] = str(e)
            say(f"mailbox check API stopped: {e}")
            break
        except IOError as e:
            out["errors"] += 1
            _count(db, 0, None, error=str(e)[:300])
            db.execute("""update public.email_api_checks set tries = tries + 1, note = %s, checked_at = now(),
                              state = case when tries + 1 >= %s then 'error' else 'queued' end
                          where email = %s""", (str(e)[:300], MAX_TRIES, em))
            continue
        res = (body.get("result") or "").strip().lower()
        res = res if res in ("valid", "invalid", "unknown") else "unknown"
        db.execute("""update public.email_api_checks set state = 'done', result = %s, reason = %s, accept_all = %s,
                          disposable = %s, role = %s, free = %s, safe_to_send = %s, did_you_mean = %s, tries = 0,
                          note = '', checked_at = now()
                      where email = %s""",
                   (res, (body.get("reason") or "")[:60], _bool(body.get("accept_all")), _bool(body.get("disposable")),
                    _bool(body.get("role")), _bool(body.get("free")), _bool(body.get("safe_to_send")),
                    (body.get("did_you_mean") or "")[:200], em))
        _count(db, 0 if res == "unknown" else 1, credits, error="")
        out["checked"] += 1
        out[res] += 1
    out["left_today"] = left_today(db, daily)
    out["queue"] = queue_size(db)
    return out


# ------------------------------------------------------------------------------------------------ command line
def main():
    C.utf8_console()
    ap = argparse.ArgumentParser(description="mailbox check with the QuickEmailVerification API")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="settings, calls today, queue (changes nothing)")
    g.add_argument("--test", metavar="EMAIL", help="one call to the free sandbox (no credit used)")
    g.add_argument("--run", action="store_true", help="check queued emails now (within today's limit)")
    ap.add_argument("--max", type=int, help="with --run: at most this many calls")
    a = ap.parse_args()
    key, on, daily = settings()

    if a.test:
        if not key:
            sys.exit("EMAIL_QEV_KEY is not set in engine/.env")
        try:
            body, credits = call(a.test.strip().lower(), key, sandbox=True)
        except (Stop, IOError) as e:
            sys.exit(f"sandbox call failed: {e}")
        for k in ("email", "result", "reason", "accept_all", "disposable", "role", "free", "safe_to_send", "did_you_mean"):
            print(f"  {k:13} {body.get(k)!r}")
        print(f"  -> the rules would see: {verdict(body.get('result'), _bool(body.get('accept_all')), _bool(body.get('disposable')))}")
        return

    import run_sql
    db = run_sql.connect()
    if not ready(db):
        sys.exit("the tables are missing: run  python engine/run_sql.py engine/sql/email_check_7.sql --apply")
    if a.check:
        calls, charged, credits, err = usage(db)
        counts = dict(db.execute("select state || ':' || result, count(*) from public.email_api_checks group by 1").fetchall())
        print(f"key: {'set' if key else 'NOT SET (EMAIL_QEV_KEY in engine/.env)'}   switch: {'on' if on else 'off'}   "
              f"daily limit: {daily}")
        print(f"today (UTC {today()}): {calls} calls, {charged} charged, credits left "
              f"{credits if credits is not None else '?'}, {left_today(db, daily)} calls left")
        if err:
            print(f"last error today: {err}")
        print(f"queue: {queue_size(db):,}   answers: " + ", ".join(f"{k} {v:,}" for k, v in sorted(counts.items())))
        return
    if not on:
        sys.exit("the mailbox check API is off: set EMAIL_QEV_KEY (and EMAIL_QEV=on) in engine/.env")
    r = process(db, max_calls=a.max)
    print(f"checked {r['checked']} (valid {r['valid']}, invalid {r['invalid']}, unknown {r['unknown']}), "
          f"errors {r['errors']}; {r.get('left_today', 0)} calls left today; queue {r.get('queue', 0):,}"
          + (f"; stopped: {r['stopped']}" if r["stopped"] else ""))
    if r["checked"]:
        print("the next email check uses the answers:  python email_validate.py --apply  (or wait for the worker)")


if __name__ == "__main__":
    main()
