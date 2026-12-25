"""
OPTIONAL mailbox check over SMTP (like Apollo / NeverBounce): ask the domain's mail server "would you take mail for
this address?" and stop right there: no message is ever sent (no DATA command). Used by email_validate.py --level smtp.

OFF BY DEFAULT (rules v4). It is a separate module for a future server / VPS with port 25 open. Switch it on with
    EMAIL_SMTP_CHECK=on
in engine/.env, then run python email_validate.py --apply --level smtp. Until then the mailbox check comes from the
QuickEmailVerification API (email_qev.py), and this module is never used.
Needs (else this level is skipped and the rest of the check still runs):
  * outgoing port 25 open. Most home internet blocks it (this PC: blocked); a small server / VPS usually has it.
  * an HONEST identity in engine/.env (a host name and an address of a domain you own):
        EMAIL_CHECK_HELO=mail.yourdomain.com
        EMAIL_CHECK_FROM=verify@yourdomain.com
Polite: one connection per mail server at a time, PAUSE seconds between connections to the same server, at most 5
addresses per connection, one made-up address per domain to find servers that say "yes" to every address
(accept-all / catch-all). Every answer is kept, so an address is not asked again for 30 days.
Answers: accepted | rejected (mailbox does not exist) | unknown (greylisting, blocked, timeout, 252 ...).
"""
import random
import re
import smtplib
import socket
import string
import threading
import time

PAUSE = 3.0
MAX_PER_SESSION = 5
_user_unknown = re.compile(r"5\.1\.(?:0|1|10)\b|5\.4\.1\b|user unknown|no such user|unknown user|does not exist|"
                           r"unknown recipient|recipient not found|invalid recipient|mailbox unavailable|"
                           r"mailbox not found|address rejected|no mailbox|not our customer", re.I)
_lock = threading.Lock()
_last_at = {}             # mail server -> when we last connected


def port25_open(host, timeout=8.0, port=25):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def _verdict(code, msg):
    text = msg.decode("utf-8", "replace") if isinstance(msg, bytes) else str(msg)
    if code in (250, 251):
        return "accepted"
    if 500 <= code < 600 and _user_unknown.search(f"{code} {text}"):
        return "rejected"
    return "unknown"


def _wait_turn(host):
    while True:
        with _lock:
            last = _last_at.get(host, 0.0)
            now = time.monotonic()
            if now - last >= PAUSE:
                _last_at[host] = now
                return
        time.sleep(PAUSE - (now - last))


def probe_domain(mx_hosts, emails, helo, mail_from, port=25, timeout=15.0):
    """emails: addresses of ONE domain. Returns ({email: accepted|rejected|unknown}, catch_all True/False/None, note)."""
    emails = list(dict.fromkeys(emails))[:MAX_PER_SESSION]
    domain = emails[0].split("@", 1)[1]
    fake = "".join(random.choices(string.ascii_lowercase + string.digits, k=14)) + "-no-such-mailbox"
    note = "no mail server reached"
    for host in mx_hosts[:2]:
        _wait_turn(host)
        s = smtplib.SMTP(timeout=timeout, local_hostname=helo)
        try:
            code, msg = s.connect(host, port)
            if code != 220:
                note = f"{host}: greeting {code}"
                continue
            code, msg = s.ehlo()
            if not 200 <= code < 300:
                code, msg = s.helo()
            code, msg = s.mail(mail_from)
            if code >= 400:
                return {e: "unknown" for e in emails}, None, f"{host}: sender refused ({code})"
            out = {}
            for e in emails:
                code, msg = s.rcpt(e)
                out[e] = _verdict(code, msg)
            code, msg = s.rcpt(f"{fake}@{domain}")
            fake_says = _verdict(code, msg)
            catch_all = True if fake_says == "accepted" else False if fake_says == "rejected" else None
            try:
                s.rset()
                s.quit()
            except (smtplib.SMTPException, OSError):
                pass
            return out, catch_all, host
        except (smtplib.SMTPException, OSError) as e:
            note = f"{host}: {type(e).__name__}: {e}"
        finally:
            try:
                s.close()
            except OSError:
                pass
    return {e: "unknown" for e in emails}, None, note
