"""
READ YOUR OUTREACH MAILBOX FOR "FIND EMAIL": bounces and replies mark the guessed addresses by themselves.

Admin > Email check > Find email guesses a person's address. On an accept-all mail server nothing can be confirmed
without sending, so YOU send to the best guess from your own mailbox. This script reads that mailbox (IMAP, read-only:
nothing is sent, moved, deleted or marked as read) and looks only for two things about the guessed addresses:
  bounce   a delivery failure report (mailer-daemon / postmaster, "550 5.1.1 user unknown") for a guessed address
           -> marked "bounced": its pattern goes last on that domain, and the address gets a hard_bounce in
              email_events, so the checker counts it invalid everywhere (as any other bounce).
           A temporary failure (4.x.x, mailbox full, try later) is NOT a bounce and is left alone.
  reply    a mail FROM a guessed address (a reply or an out-of-office): that mailbox exists and is read
           -> marked "worked": its pattern goes first on that domain (and an earlier hard_bounce of it is cancelled
              with a bounce_cleared event).
A real accept-all server often does not bounce a wrong address at all (Google catch-all routing hands it to the
admin), so "no bounce" proves nothing; only a reply does. Marks are added to email_finder_feedback (add-only;
engine/sql/email_check_11.sql). A message only counts when it is newer than the address's last mark.

Settings in engine/.env (only these EMAIL_MAILBOX_* lines are read; the password is never printed):
  EMAIL_MAILBOX_USER=outreach@yourdomain.example      the mailbox you send the guesses from
  EMAIL_MAILBOX_PASS=...
  EMAIL_MAILBOX_HOST=imap.hostinger.com               (default)   EMAIL_MAILBOX_PORT=993 (default, SSL)
  EMAIL_MAILBOX_DAYS=14                               how far back to read (default 14)
Without EMAIL_MAILBOX_USER / _PASS it does nothing ("mailbox reading off").

  python email_mailbox.py            read and mark (the worker runs this every 15 minutes)
  python email_mailbox.py --dry      read and show what would be marked, write nothing
  python email_mailbox.py --check    only log in and list the folders that would be read
"""
import argparse
import email
import imaplib
import os
import re
import socket
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

import common as C

MAX_PER_FOLDER = 1000          # newest messages per folder per run
TARGET_DAYS = 120              # guesses from finds of the last 120 days are watched

# --- settings --------------------------------------------------------------------------------------------------------

def settings():
    """EMAIL_MAILBOX_* from engine/.env (nothing else is read)"""
    vals = {}
    if os.path.exists(C.ENV_FILE):
        with open(C.ENV_FILE, encoding="utf-8-sig") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip().startswith("EMAIL_MAILBOX_"):
                        vals[k.strip()] = v.strip().strip('"').strip("'")
    return {
        "user": vals.get("EMAIL_MAILBOX_USER", ""),
        "password": vals.get("EMAIL_MAILBOX_PASS", ""),
        "host": vals.get("EMAIL_MAILBOX_HOST", "") or "imap.hostinger.com",
        "port": int(vals.get("EMAIL_MAILBOX_PORT", "") or 993),
        "days": max(1, min(90, int(vals.get("EMAIL_MAILBOX_DAYS", "") or 14))),
    }


def hide(text, s):
    """an error text without the password"""
    text = str(text)
    return text.replace(s["password"], "***") if s.get("password") else text

# --- the find patterns (same as web/lib/emailFinder.ts) ----------------------------------------------------------------

# a pattern is written with the parts first / last (the whole name), f / l (its first letter), f3 / l2 (its first
# letters, any number), fe / le3 (its last letters) and the separators . _ - ("f.l.last", "f2l2", "f2.le4"); the 13
# usual ones are tried first, then any other combination (web/lib/emailFinder.ts is the same)
PATTERN_KEYS = ["first.last", "first", "flast", "firstlast", "f.last", "first_last", "firstl", "first.l", "last",
                "last.first", "lastf", "first-last", "lastfirst"]
PART = re.compile(r"first|last|[fl]e?\d{0,2}|[._-]")
SEP = {".", "_", "-"}


def pattern_parts(key):
    """'f.l.last' -> ['f', '.', 'l', '.', 'last']; None = not a pattern"""
    s, out = (key or "").lower(), []
    while s:
        m = PART.match(s)
        if not m:
            return None
        t, s = m.group(0), s[m.end():]
        if t not in SEP and t not in ("first", "last"):
            n = int(t.lstrip("fle") or 1)
            if not 1 <= n <= 20:
                return None
            t = t[0] + ("e" if t[1:2] == "e" else "") + ("" if n == 1 else str(n))     # f1 -> f, le1 -> le
        out.append(t)
    names = sum(t not in SEP for t in out)
    sep_ok = all(t not in SEP or (0 < i < len(out) - 1 and out[i + 1] not in SEP) for i, t in enumerate(out))
    return out if 1 <= names <= 4 and sep_ok and len(key) <= 20 else None


def make_local(key, f, l):
    parts = pattern_parts(key)
    if not parts or not f or (not l and any(t[0] == "l" for t in parts)):
        return ""
    return "".join(take(t, f, l) for t in parts)[:64]


def take(t, f, l):
    """the letters a part takes: first / last whole, f3 the first 3 of the first name, le2 the last 2 of the last"""
    if t in SEP:
        return t
    if t in ("first", "last"):
        return f if t == "first" else l
    w, n = (f if t[0] == "f" else l), int(t.lstrip("fle") or 1)
    return w[-n:] if t[1:2] == "e" else w[:n]


def any_pattern(local, f, l):
    """any pattern (up to 4 name parts) that makes local from f / l, simplest first ('' = none)"""
    vals = [("first", f), ("last", l), ("f", f[:1]), ("l", l[:1])]
    vals += [(k + str(n), v[:n]) for n in range(2, 9) for k, v in (("f", f), ("l", l)) if len(v) > n]
    vals += [(k + "e" + ("" if n == 1 else str(n)), v[-n:]) for n in range(1, 9) for k, v in (("f", f), ("l", l)) if len(v) > n]

    def walk(rest, names, prev, most):
        if not rest:
            return "" if names else None
        if names < most:
            for k, v in vals:
                if v and rest.startswith(v):
                    tail = walk(rest[len(v):], names + 1, k, most)
                    if tail is not None:
                        return k + tail
        if names and prev not in SEP and rest[0] in SEP:
            tail = walk(rest[1:], names, rest[0], most)
            if tail:
                return rest[0] + tail
        return None

    # the fewest parts first: "rter" of Porter is le4, not le + le3
    return next((p for most in range(1, 5) if (p := walk(local, 0, "", most))), "")


def name_parts(name):
    import unicodedata
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return [w for w in re.split(r"[^a-z]+", s) if w]


def pattern_of(local, first, last):
    """the pattern of THIS person's address; every split of the name into first / last is tried ('' = none)"""
    words = name_parts(first) + name_parts(last)
    lc = local.lower()
    splits = [("".join(words[:k]), "".join(words[k:])) for k in range(1, len(words) + 1)]
    for f, l in splits:
        for p in PATTERN_KEYS:
            if make_local(p, f, l) == lc:
                return p
    for f, l in splits:
        p = any_pattern(lc, f, l)
        if p and make_local(p, f, l) == lc:
            return p
    return ""

# --- reading one message ---------------------------------------------------------------------------------------------

BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster|mail delivery|delivery subsystem|mail administrator", re.I)
BOUNCE_SUBJECT = re.compile(r"undeliver|delivery status notification \(failure\)|returned mail|failure notice|"
                            r"delivery has failed|delivery failure|mail delivery failed|could not be delivered|"
                            r"not delivered", re.I)
# the address does not exist (5.1.x, 5.2.1 disabled, or the words). NOT a bounce of the address: 5.7.x / spam /
# blocked / policy (our mail was refused, the mailbox may well exist) and 4.x.x / mailbox full (temporary).
NOT_EXIST_CODE = re.compile(r"\b5\.1\.(?:0|1|10|6)\b|\b5\.2\.1\b")
NOT_EXIST_WORDS = re.compile(r"does ?n[o']t exist|user unknown|unknown user|no such user|address not found|"
                             r"recipient not found|invalid recipient|no mailbox|mailbox unavailable|"
                             r"address couldn'?t be found|wasn'?t found|account (?:has been )?disabled|"
                             r"no such (?:recipient|address|mailbox)", re.I)
POLICY = re.compile(r"\b5\.7\.[0-9]+\b|spam|blocked|blacklist|block ?list|policy|reputation|\bspf\b|dmarc|dkim|"
                    r"authenticat|rate limit|too many", re.I)


def not_exist(text, status=""):
    """the words of a failure (and its status code): does it say the ADDRESS does not exist? -> the matched words"""
    code = NOT_EXIST_CODE.search(status) or NOT_EXIST_CODE.search(text)
    if code:
        return code.group(0)
    words = NOT_EXIST_WORDS.search(text)
    if words and not POLICY.search(text):
        return words.group(0)
    return ""
ADDR = re.compile(r"[a-z0-9._%+-]{1,64}@(?:[a-z0-9-]+\.)+[a-z]{2,63}", re.I)


def header(msg, name):
    try:
        return str(make_header(decode_header(msg.get(name, "") or "")))
    except Exception:  # noqa: BLE001  (a broken header is just empty)
        return str(msg.get(name, "") or "")


def when_of(msg):
    try:
        d = parsedate_to_datetime(msg.get("Date", ""))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return datetime.now(timezone.utc)


def texts(msg):
    """the readable text of a message, its attached original included"""
    out = []
    for part in msg.walk():
        if part.get_content_maintype() == "text":
            try:
                raw = part.get_payload(decode=True) or b""
                out.append(raw.decode(part.get_content_charset() or "utf-8", "replace"))
            except Exception:  # noqa: BLE001
                pass
        elif part.get_content_type() in ("message/rfc822-headers", "text/rfc822-headers"):
            out.append(str(part.get_payload()))
    return "\n".join(out)


def dsn_recipients(msg):
    """a standard delivery report (message/delivery-status): {address: (status, diagnostic)} of the failed ones"""
    found = {}
    for part in msg.walk():
        if part.get_content_type() != "message/delivery-status":
            continue
        blocks = part.get_payload()
        if isinstance(blocks, str):          # some servers send it as plain text
            blocks = [email.message_from_string(b) for b in re.split(r"\n\s*\n", blocks) if b.strip()]
        for b in blocks:
            if not hasattr(b, "get"):
                continue
            rcpt = (b.get("Final-Recipient") or b.get("Original-Recipient") or "").split(";")[-1].strip().strip("<>").lower()
            action = (b.get("Action") or "").strip().lower()
            status = (b.get("Status") or "").strip()
            diag = " ".join((b.get("Diagnostic-Code") or "").split())
            if rcpt and "@" in rcpt and (action == "failed" or status.startswith("5")):
                found[rcpt] = (status, diag)
    return found


def classify(msg, targets):
    """-> [(address, 'bounced' | 'worked', why)] for the guessed addresses (targets) this message is about"""
    frm = header(msg, "From")
    subject = header(msg, "Subject")
    sender = parseaddr(frm)[1].lower()
    report = msg.get_content_type() == "multipart/report" or bool(BOUNCE_FROM.search(frm)) or \
        (bool(BOUNCE_SUBJECT.search(subject)) and sender not in targets)
    if report:
        dsn = dsn_recipients(msg)
        if dsn:
            out = []
            for a, (status, diag) in dsn.items():
                said = not_exist(diag, status) if a in targets and status.startswith("5") else ""
                if said:
                    out.append((a, "bounced", f"delivery report {status}: {said}"))
            return out
        body = texts(msg)
        said = not_exist(body)
        if not said:
            return []                            # temporary, refused for spam / policy, a delay warning, or no bounce
        mentioned = {m.lower() for m in ADDR.findall(body)} & targets
        return [(a, "bounced", f"bounce message: {said}") for a in sorted(mentioned)]
    if sender in targets:
        auto = (msg.get("Auto-Submitted", "") or "").lower() not in ("", "no") or msg.get("X-Autoreply") or \
            re.search(r"out of (the )?office|automatic reply|auto.?reply|away from", subject, re.I)
        return [(sender, "worked", "out-of-office reply" if auto else "reply")]
    return []

# --- the database ------------------------------------------------------------------------------------------------------

def targets_of(db):
    """guessed addresses of recent finds -> (job_id, domain, pattern); the newest find wins"""
    rows = db.execute("""
        select i.email, s.job_id, s.domain, s.first_name, s.last_name
          from public.email_finder_searches s
          join public.email_verify_items i on i.job_id = s.job_id
         where s.created_at > now() - make_interval(days => %s) and i.email <> ''
         order by s.job_id""", (TARGET_DAYS,)).fetchall()
    out = {}
    for em, job, dom, first, last in rows:
        em = em.lower()
        out[em] = (job, dom, pattern_of(em.split("@")[0], first, last))
    return out


def last_marks(db, emails):
    if not emails:
        return {}
    rows = db.execute("""select distinct on (email) email, outcome, created_at from public.email_finder_feedback
                          where email = any(%s) order by email, id desc""", (list(emails),)).fetchall()
    return {e: (o, t) for e, o, t in rows}


def save(db, email_, info, outcome, why, when):
    job, dom, pattern = info
    db.execute("""insert into public.email_finder_feedback (job_id, domain, email, pattern, outcome, created_by)
                  values (%s, %s, %s, %s, %s, null)""", (job, dom, email_, pattern[:20], outcome))
    last = db.execute("""select event from public.email_events where email = %s
                          and event in ('hard_bounce', 'bounce_cleared') order by event_at desc, id desc limit 1""",
                      (email_,)).fetchone()
    last = last[0] if last else ""
    if outcome == "bounced" and last != "hard_bounce":
        db.execute("insert into public.email_events (email, event, event_at, note) values (%s, 'hard_bounce', %s, %s)",
                   (email_, when, f"Find email: {why} (read from the outreach mailbox)"[:300]))
    elif outcome == "worked" and last == "hard_bounce":       # a reply: the mailbox exists after all
        db.execute("insert into public.email_events (email, event, event_at, note) values (%s, 'bounce_cleared', %s, %s)",
                   (email_, when, f"Find email: {why} came from it (read from the outreach mailbox)"[:300]))

# --- the mailbox -------------------------------------------------------------------------------------------------------

def folders_of(imap):
    """INBOX plus any junk / spam folder (bounces often land there)"""
    names = []
    typ, data = imap.list()
    for raw in (data or []) if typ == "OK" else []:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
        m = re.search(r'"([^"]+)"\s*$', line) or re.search(r"(\S+)\s*$", line)
        if m and "\\noselect" not in line.lower():
            names.append(m.group(1))
    pick = [n for n in names if n.upper() == "INBOX" or re.search(r"junk|spam", n, re.I)]
    return pick or ["INBOX"]


def read_mailbox(s, since_days):
    """-> (messages, folders): every message of the last days, read-only (BODY.PEEK keeps them unread)"""
    imap = imaplib.IMAP4_SSL(s["host"], s["port"], timeout=60)
    try:
        imap.login(s["user"], s["password"])
        folders = folders_of(imap)
        since = (datetime.now(timezone.utc) - timedelta(days=since_days)).strftime("%d-%b-%Y")
        msgs = []
        for f in folders:
            typ, _ = imap.select(f'"{f}"', readonly=True)
            if typ != "OK":
                continue
            typ, data = imap.search(None, "SINCE", since)
            ids = (data[0].split() if typ == "OK" and data and data[0] else [])[-MAX_PER_FOLDER:]
            for i in ids:
                typ, d = imap.fetch(i, "(BODY.PEEK[])")
                for item in d or []:
                    if isinstance(item, tuple) and len(item) >= 2:
                        msgs.append(email.message_from_bytes(item[1]))
        return msgs, folders
    finally:
        try:
            imap.logout()
        except Exception:  # noqa: BLE001
            pass


def run(dry=False, check=False):
    s = settings()
    if not s["user"] or not s["password"]:
        print("mailbox reading off (EMAIL_MAILBOX_USER / EMAIL_MAILBOX_PASS not set in engine/.env)")
        return 0
    try:
        if check:
            imap = imaplib.IMAP4_SSL(s["host"], s["port"], timeout=60)
            imap.login(s["user"], s["password"])
            print(f"mailbox: logged in to {s['host']} as {s['user']}; folders read: {', '.join(folders_of(imap))}")
            imap.logout()
            return 0
        import run_sql
        db = run_sql.connect()
        if not db.execute("select to_regclass('public.email_finder_feedback')").fetchone()[0]:
            print("mailbox: engine/sql/email_check_11.sql not run yet - nothing to mark")
            return 0
        targets = targets_of(db)
        if not targets:
            print("mailbox: no recent find to watch")
            return 0
        msgs, folders = read_mailbox(s, s["days"])
        seen = {}                            # address -> newest (when, outcome, why)
        for m in msgs:
            for a, outcome, why in classify(m, set(targets)):
                w = when_of(m)
                if a not in seen or w > seen[a][0]:
                    seen[a] = (w, outcome, why)
        marks = last_marks(db, seen.keys())
        done = {"bounced": 0, "worked": 0}
        for a, (w, outcome, why) in sorted(seen.items()):
            last = marks.get(a)
            if last and (last[0] == outcome or last[1] >= w):
                continue                     # already marked so, or marked by hand after this message
            print(f"   {'would mark' if dry else 'marked'} {a}: {outcome} ({why}, {w:%d %b %H:%M})")
            if not dry:
                save(db, a, targets[a], outcome, why, w)
            done[outcome] += 1
        print(f"mailbox: read {len(msgs)} messages in {len(folders)} folder(s); "
              f"{'would mark' if dry else 'marked'} {done['bounced']} bounced, {done['worked']} worked")
        return 0
    except imaplib.IMAP4.error as e:
        print(f"mailbox: login or read refused by {s['host']} ({hide(e, s)[:200]}) - check EMAIL_MAILBOX_USER / _PASS")
        return 1
    except (OSError, socket.timeout) as e:
        print(f"mailbox: could not reach {s['host']}:{s['port']} ({hide(e, s)[:200]})")
        return 1


def main():
    ap = argparse.ArgumentParser(description="read the outreach mailbox: bounces and replies mark Find email guesses")
    ap.add_argument("--dry", action="store_true", help="show what would be marked, write nothing")
    ap.add_argument("--check", action="store_true", help="only log in and list the folders")
    a = ap.parse_args()
    C.utf8_console()
    raise SystemExit(run(dry=a.dry, check=a.check))


if __name__ == "__main__":
    main()
