"""
OUR OWN mailbox check over SMTP: ask the domain's mail server "would you take mail for this address?" and stop
right there: no message is ever sent (no DATA command). Used by email_validate.py --level smtp.

OFF BY DEFAULT. Switch it on with
    EMAIL_SMTP_CHECK=on
in engine/.env, then run python email_validate.py --apply --level smtp. Until then no mailbox is tested.
Needs (else this level is skipped and the rest of the check still runs):
  * outgoing port 25 open. Many home and cloud networks block it (see: python email_validate.py --check).
  * an HONEST identity in engine/.env (a host name and an address of a domain you own):
        EMAIL_CHECK_HELO=mail.yourdomain.com
        EMAIL_CHECK_FROM=verify@yourdomain.com
Polite: one connection per mail server at a time, PAUSE seconds between connections to the same server, at most 5
addresses per connection, one made-up address per domain to find servers that say "yes" to every address
(accept-all / catch-all). Every answer is kept, so an address is not asked again for 30 days.
Answers: accepted | rejected (mailbox does not exist) | unknown (the server answered, but not clearly: greylisting,
blocked, 252 ...) | no_connect (no mail server greeted us: down, or the network blocks port 25).
"rejected" only on a clear answer about the MAILBOX: the enhanced codes 5.1.1 / 5.1.3 / 5.1.6 / 5.1.10 / 5.2.1 /
5.4.1 (Microsoft 365), or user-unknown words without a policy code. A policy block (5.7.x, "sender ... rejected",
our IP on a blocklist) says nothing about the mailbox: unknown. A full mailbox (5.2.2, over quota): unknown.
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
_ENH = re.compile(r"\s*([245])\.(\d{1,3})\.(\d{1,3})\b")      # enhanced status code at the start (RFC 2034)
# codes that answer for the MAILBOX: does not exist / bad address / moved / null MX / disabled / Microsoft 365 (DBEB)
NO_MAILBOX = {"5.1.1", "5.1.3", "5.1.6", "5.1.10", "5.2.1", "5.4.1"}
_NO_USER = re.compile(r"user unknown|unknown user|no such (?:user|recipient|mailbox|address)|does ?n[o']t exist|"
                      r"unknown (?:recipient|mailbox|address)|recipient (?:not found|unknown)|invalid (?:recipient|mailbox)|"
                      r"mailbox (?:not found|unavailable|does not exist|disabled)|no mailbox|not our customer|"
                      r"user not found|address (?:not found|unknown)|unrouteable address|account (?:is )?disabled", re.I)
# the server refuses US (IP, sender, HELO, rate), not the address: never a "no such mailbox"
_BLOCKED = re.compile(r"\bsender\b|spamhaus|spamcop|barracuda|black ?list|block ?list|blocked|reputation|policy|"
                      r"\brelay|\bhelo\b|\behlo\b|reverse dns|\bptr\b|rdns|\bspf\b|dmarc|authenticat|not authori[sz]ed|"
                      r"banned|rate limit|too many|try (?:again )?later|gr[ae]y ?list|temporar|client host|your ip|ip address",
                      re.I)
_FULL = re.compile(r"\b[45]\.2\.2\b|mailbox (?:is )?full|over ?quota|quota exceeded|insufficient (?:system )?storage", re.I)
_lock = threading.Lock()
_last_at = {}             # mail server -> when we last connected


def port25_open(host, timeout=8.0, port=25):
    """True only when the mail server's greeting (220) arrives. A VPN or firewall may accept the connection and then
    pass nothing on (seen with Proton VPN), so a connection alone proves nothing."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            ok = s.recv(128).startswith(b"220")
            try:
                s.sendall(b"QUIT\r\n")
            except OSError:
                pass
            return ok
    except OSError:
        return False


def _text(msg):
    return " ".join((msg.decode("utf-8", "replace") if isinstance(msg, bytes) else str(msg)).split())


def _verdict(code, msg):
    """accepted | rejected | unknown for one RCPT answer. "rejected" only when the server clearly speaks about the
    mailbox (see the module text); when in doubt: unknown (a wrong "invalid" costs a real customer)"""
    text = _text(msg)
    if code in (250, 251):
        return "accepted"
    if not 500 <= code < 600:
        return "unknown"                           # 252 (cannot check), 4xx (greylisting, busy, full, rate limit)
    m = _ENH.match(text)
    enh = ".".join(m.groups()) if m else ""
    if _FULL.search(text) or enh.startswith("5.7.") or re.search(r"\bsender\b", text, re.I):
        return "unknown"
    if enh in NO_MAILBOX:
        return "unknown" if re.search(r"spamhaus|black ?list|block ?list|blocked using|client host|your ip|ip address",
                                      text, re.I) else "rejected"
    if _NO_USER.search(text) and not _BLOCKED.search(text):
        return "rejected"                          # old servers without an enhanced code, 5.5.0 (Outlook.com), 5.1.0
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


def probe_domain(mx_hosts, emails, helo, mail_from, port=25, timeout=15.0, detail=None):
    """emails: addresses of ONE domain. Returns ({email: accepted|rejected|unknown|no_connect}, catch_all True/False/None,
    note).
    detail: a dict, if given, gets the server's own words per address ({email: "550 5.1.1 ..."}, "(made-up)": ...)."""
    say = detail if detail is not None else {}
    emails = list(dict.fromkeys(emails))[:MAX_PER_SESSION]
    domain = emails[0].split("@", 1)[1]
    fake = "".join(random.choices(string.ascii_lowercase + string.digits, k=14)) + "-no-such-mailbox"
    note, talked = "no mail server reached", False
    for host in mx_hosts[:2]:
        _wait_turn(host)
        s = smtplib.SMTP(timeout=timeout, local_hostname=helo)
        try:
            code, msg = s.connect(host, port)
            if code != 220:
                note = f"{host}: greeting {code}"
                continue
            talked = True
            code, msg = s.ehlo()
            if not 200 <= code < 300:
                code, msg = s.helo()
            code, msg = s.mail(mail_from)
            if code >= 400:
                say["(sender)"] = f"{code} {_text(msg)}"[:300]
                return {e: "unknown" for e in emails}, None, f"{host}: sender refused ({code})"
            out = {}
            for e in emails:
                code, msg = s.rcpt(e)
                out[e] = _verdict(code, msg)
                say[e] = f"{code} {_text(msg)}"[:300]
            code, msg = s.rcpt(f"{fake}@{domain}")
            fake_says = _verdict(code, msg)
            say["(made-up)"] = f"{code} {_text(msg)}"[:300]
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
    return {e: "unknown" if talked else "no_connect" for e in emails}, None, note
