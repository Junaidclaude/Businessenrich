"""
OUR OWN mailbox check over SMTP: ask the domain's mail server "would you take mail for this address?" and stop
right there: no message is ever sent (no DATA command). Used by email_validate.py (website verify jobs, --level smtp).

OFF BY DEFAULT. Switch it on with
    EMAIL_SMTP_CHECK=on
in engine/.env. Needs an HONEST identity there (a host name and an address of a domain you own):
    EMAIL_CHECK_HELO=yourdomain.com
    EMAIL_CHECK_FROM=you@yourdomain.com
Polite: one connection per mail server at a time, PAUSE seconds between connections to the same server, at most 5
addresses per connection, one made-up address per domain to find servers that say "yes" to every address
(accept-all / catch-all). Every answer is kept, so an address is not asked again for 30 days.

Answers per address:
  accepted    the server said 250 / 251 to this mailbox
  rejected    the server clearly said the MAILBOX does not exist: the enhanced codes 5.1.1 / 5.1.3 / 5.1.6 /
              5.1.10 / 5.2.1 / 5.4.1 (Microsoft 365), or user-unknown words without a policy / block text
  unknown     the server answered, but not clearly: greylisting, busy, 252, full mailbox, a policy code (5.7.x)
  blocked     the server refused US (our IP is on a blocklist such as Spamhaus, or our sender / HELO): it says
              nothing about the mailbox
  no_connect  no mail server greeted us (down, or this network blocks / drops port 25)
  not_probed  we did not ask (the circuit breaker paused this server, or email_validate.py chose not to probe it
              from this IP)
Only "rejected" can make an email invalid. blocked / no_connect / not_probed / unknown never do.

CIRCUIT BREAKER (Breaker): per mail server host.
  * our checker blocked (blocklist / sender refused)   -> host 'blocked' for BLOCK_HOURS, no more connections
  * a 4xx answer (greylisting, rate limit, busy)       -> host 'paused' for TEMP_MINUTES
  * no greeting / timeout / connection reset, FAILS_TO_OPEN times in a row -> host 'paused' for NO_CONNECT_MINUTES,
    doubled on every new trip (at most MAX_PAUSE_HOURS)
  * a clear answer (250 / 550 5.1.1 ...) closes it again
While a host is blocked or paused its addresses get 'not_probed' without any connection.

IP SELF TEST (self_test): one connection to the mail server of OUR OWN sender domain, RCPT TO our own sender
address. 250 = mail servers like ours answer this IP; a block answer = our IP is on a blocklist (the server's own
words are kept, e.g. "blocked using Spamhaus"). It never asks about anyone else's address.

RELAY (EMAIL_SMTP_RELAY=user@host[:port] in engine/.env, set by email_validate.py): when this machine cannot use port
25 (home network, IP on a blocklist), the SMTP talk runs on another host over SSH: this same file is copied there
(~/relay/email_smtp.py) and runs with --relay (JSON in on stdin, JSON out). Only the mail-server talk runs there; the
database, the breaker and the pauses stay on this machine. EMAIL_SMTP_RELAY_KEY = the SSH key file (optional).
"""
import datetime as dt
import json
import os
import random
import re
import smtplib
import socket
import string
import subprocess
import sys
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
# ... and of those, the ones that refuse our IP / our identity outright (the breaker stops asking this host)
_IP_BLOCK = re.compile(r"spamhaus|spamcop|barracuda|sorbs|\bdnsbl\b|\brbl\b|black ?list(?:ed)?|block ?list(?:ed)?|"
                       r"blocked using|listed (?:at|on|in|by)|client host|your ip|ip address|\bip\b.{0,40}(?:block|reputation|listed)|"
                       r"reputation|reverse dns|\bptr\b|rdns|dynamic ip|residential|not authori[sz]ed to send|"
                       r"sender (?:address )?(?:rejected|refused|denied|blocked)|\bhelo\b.{0,40}(?:reject|refus|invalid)", re.I)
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


def is_block(code, msg):
    """True when a 4xx / 5xx answer refuses OUR checker (IP on a blocklist, bad reputation / reverse DNS, sender or
    HELO refused), not the address"""
    return 400 <= code < 600 and bool(_IP_BLOCK.search(_text(msg)))


def _verdict(code, msg):
    """accepted | rejected | blocked | unknown for one RCPT answer. "rejected" only when the server clearly speaks
    about the mailbox (see the module text); when in doubt: unknown (a wrong "invalid" costs a real customer)"""
    text = _text(msg)
    if code in (250, 251):
        return "accepted"
    if is_block(code, text):
        return "blocked"                           # about us, never about the mailbox
    if not 500 <= code < 600:
        return "unknown"                           # 252 (cannot check), 4xx (greylisting, busy, full, rate limit)
    m = _ENH.match(text)
    enh = ".".join(m.groups()) if m else ""
    if _FULL.search(text) or enh.startswith("5.7.") or re.search(r"\bsender\b", text, re.I):
        return "unknown"
    if enh in NO_MAILBOX:
        return "rejected"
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


# ------------------------------------------------------------------------------------------------ circuit breaker
def _now():
    return dt.datetime.now(dt.timezone.utc)


class Breaker:
    """per mail-server host: ok | paused | blocked (see the module text). Thread-safe. rows() / load() let
    email_validate.py keep it in the database (email_smtp_hosts) so the admin page can show it."""
    FAILS_TO_OPEN = 2
    NO_CONNECT_MINUTES = 30
    MAX_PAUSE_HOURS = 6
    TEMP_MINUTES = 30
    BLOCK_HOURS = 24

    def __init__(self):
        self.hosts, self.dirty, self._lock = {}, set(), threading.Lock()

    def _get(self, host):
        return self.hosts.setdefault(host, {"state": "ok", "reason": "", "fails": 0, "trips": 0, "code": 0, "text": "",
                                            "until": None, "ok_at": None, "fail_at": None, "provider": ""})

    def allow(self, host):
        with self._lock:
            h = self.hosts.get(host)
            return not h or h["state"] == "ok" or not h["until"] or h["until"] <= _now()

    def why(self, host):
        h = self.hosts.get(host) or {}
        return f"{h.get('state', 'ok')} ({h.get('reason', '')}) until {h['until']:%Y-%m-%d %H:%M} UTC" if h.get("until") else ""

    def ok(self, host):
        with self._lock:
            h = self._get(host)
            h.update(state="ok", reason="ok", fails=0, until=None, ok_at=_now())
            self.dirty.add(host)

    def no_connect(self, host, text):
        with self._lock:
            h = self._get(host)
            h.update(fails=h["fails"] + 1, code=0, text=text[:300], fail_at=_now())
            if h["fails"] >= self.FAILS_TO_OPEN:
                mins = min(self.NO_CONNECT_MINUTES * 2 ** h["trips"], self.MAX_PAUSE_HOURS * 60)
                h.update(state="paused", reason="no_connect", trips=h["trips"] + 1, fails=0,
                         until=_now() + dt.timedelta(minutes=mins))
            self.dirty.add(host)

    def temp(self, host, code, text):
        with self._lock:
            h = self._get(host)
            h.update(state="paused", reason="temp_refused", code=code, text=text[:300], fail_at=_now(),
                     trips=h["trips"] + 1, until=_now() + dt.timedelta(minutes=self.TEMP_MINUTES))
            self.dirty.add(host)

    def blocked(self, host, code, text):
        with self._lock:
            h = self._get(host)
            h.update(state="blocked", reason="ip_blocked", code=code, text=text[:300], fail_at=_now(),
                     trips=h["trips"] + 1, until=_now() + dt.timedelta(hours=self.BLOCK_HOURS))
            self.dirty.add(host)

    def rows(self, only_dirty=True):
        with self._lock:
            keys = list(self.dirty) if only_dirty else list(self.hosts)
            self.dirty.clear()
            return [(k, dict(self.hosts[k])) for k in keys if k in self.hosts]

    def load(self, rows):
        """rows: [(host, state, reason, fails, trips, code, text, until, ok_at, fail_at, provider)] from the database"""
        with self._lock:
            for host, state, reason, fails, trips, code, text, until, ok_at, fail_at, provider in rows:
                self.hosts[host] = {"state": state, "reason": reason, "fails": fails, "trips": trips, "code": code or 0,
                                    "text": text or "", "until": until, "ok_at": ok_at, "fail_at": fail_at,
                                    "provider": provider or ""}


# ------------------------------------------------------------------------------------------------ probe
def _session(host, port, timeout, helo):
    """connect + greeting. (smtp, '') when the server greeted with 220, else (None, why) and the answer code"""
    s = smtplib.SMTP(timeout=timeout, local_hostname=helo)
    try:
        code, msg = s.connect(host, port)
    except smtplib.SMTPConnectError as e:              # a 4xx / 5xx greeting
        _close(s)
        return None, e.smtp_code, _text(e.smtp_error)
    except (smtplib.SMTPException, OSError) as e:
        _close(s)
        return None, 0, f"{type(e).__name__}: {e}"
    if code != 220:
        _close(s)
        return None, code, _text(msg)
    return s, 220, _text(msg)


def _close(s):
    try:
        s.close()
    except OSError:
        pass


def _bye(s):
    try:
        s.rset()
        s.quit()
    except (smtplib.SMTPException, OSError):
        pass
    _close(s)


def probe_domain(mx_hosts, emails, helo, mail_from, port=25, timeout=15.0, detail=None, breaker=None):
    """emails: addresses of ONE domain. Returns ({email: accepted|rejected|unknown|blocked|no_connect|not_probed},
    catch_all True/False/None, note).
    detail: a dict, if given, gets the server's own words per address ({email: "550 5.1.1 ..."}, "(made-up)": ...).
    breaker: a Breaker, if given: paused / blocked hosts are skipped and every answer updates it."""
    if RELAY:
        return _relay_probe(mx_hosts, emails, helo, mail_from, port, timeout, detail, breaker)
    say = detail if detail is not None else {}
    emails = list(dict.fromkeys(emails))[:MAX_PER_SESSION]
    domain = emails[0].split("@", 1)[1]
    fake = "".join(random.choices(string.ascii_lowercase + string.digits, k=14)) + "-no-such-mailbox"
    note, tried = "no mail server reached", False
    for host in mx_hosts[:2]:
        if breaker and not breaker.allow(host):
            note = f"{host}: not asked, {breaker.why(host)}"
            continue
        tried = True
        _wait_turn(host)
        s, code, text = _session(host, port, timeout, helo)
        if s is None:
            say["(greeting)"] = f"{code} {text}"[:300] if code else text[:300]
            if code and is_block(code, text):
                if breaker:
                    breaker.blocked(host, code, text)
                return {e: "blocked" for e in emails}, None, f"{host}: our checker is blocked ({code} {text})"[:300]
            if 400 <= code < 500:
                if breaker:
                    breaker.temp(host, code, text)
                return {e: "unknown" for e in emails}, None, f"{host}: busy / try later ({code} {text})"[:300]
            if breaker:
                breaker.no_connect(host, text or f"greeting {code}")
            note = f"{host}: {text or f'greeting {code}'}"[:300]
            continue
        try:
            code, msg = s.ehlo()
            if not 200 <= code < 300:
                code, msg = s.helo()
            code, msg = s.mail(mail_from)
            if code >= 400:
                text = _text(msg)
                say["(sender)"] = f"{code} {text}"[:300]
                if breaker:
                    (breaker.temp if code < 500 and not is_block(code, text) else breaker.blocked)(host, code, text)
                st = "unknown" if code < 500 and not is_block(code, text) else "blocked"
                return {e: st for e in emails}, None, f"{host}: sender refused ({code} {text})"[:300]
            out = {}
            for i, e in enumerate(emails):
                code, msg = s.rcpt(e)
                v = _verdict(code, msg)
                say[e] = f"{code} {_text(msg)}"[:300]
                if v == "blocked" or 400 <= code < 500:
                    # refused us, or "try later": no more questions on this connection (polite), the rest the same
                    rest = "blocked" if v == "blocked" else "unknown"
                    out.update({x: rest for x in emails[i:]})
                    if breaker:
                        (breaker.blocked if v == "blocked" else breaker.temp)(host, code, _text(msg))
                    _bye(s)
                    return out, None, f"{host}: {'our checker is blocked' if v == 'blocked' else 'try later'} ({code} {_text(msg)})"[:300]
                out[e] = v
            code, msg = s.rcpt(f"{fake}@{domain}")
            fake_says = _verdict(code, msg)
            say["(made-up)"] = f"{code} {_text(msg)}"[:300]
            catch_all = True if fake_says == "accepted" else False if fake_says == "rejected" else None
            if breaker:
                breaker.ok(host)
            _bye(s)
            return out, catch_all, host
        except (smtplib.SMTPException, OSError) as e:
            note = f"{host}: {type(e).__name__}: {e}"[:300]
            if breaker:
                breaker.no_connect(host, note)
            _close(s)
    if not tried:
        return {e: "not_probed" for e in emails}, None, note
    return {e: "no_connect" for e in emails}, None, note


def self_test(mx_hosts, helo, mail_from, port=25, timeout=20.0, breaker=None):
    """does a mail server answer THIS IP? One connection to our own domain's mail server, RCPT TO our own address.
    Returns (status, host, words): ok | blocked | unknown | no_connect, the server's own words (greeting / RCPT)."""
    if RELAY:
        return _relay_self_test(mx_hosts, helo, mail_from, port, timeout, breaker)
    words = "no mail server reached"
    for host in mx_hosts[:2]:
        _wait_turn(host)
        s, code, text = _session(host, port, timeout, helo)
        if s is None:
            words = f"{code} {text}" if code else text
            if code and is_block(code, text):
                if breaker:
                    breaker.blocked(host, code, text)
                return "blocked", host, words[:300]
            if breaker:
                breaker.no_connect(host, words)
            continue
        try:
            s.ehlo()
            code, msg = s.mail(mail_from)
            if code < 400:
                code, msg = s.rcpt(mail_from)
            words = f"{code} {_text(msg)}"[:300]
            _bye(s)
            if code in (250, 251):
                if breaker:
                    breaker.ok(host)
                return "ok", host, words
            if is_block(code, msg):
                if breaker:
                    breaker.blocked(host, code, _text(msg))
                return "blocked", host, words
            return "unknown", host, words
        except (smtplib.SMTPException, OSError) as e:
            words = f"{host}: {type(e).__name__}: {e}"[:300]
            if breaker:
                breaker.no_connect(host, words)
            _close(s)
    return "no_connect", (mx_hosts[:1] or [""])[0], words[:300]


# ------------------------------------------------------------------------------------------------ relay
RELAY = ""                # "user@host[:port]": run the SMTP talk on that host over SSH (see the module text)
RELAY_KEY = ""            # SSH key file for it ("" = ssh's own default keys)
RELAY_FILE = "relay/email_smtp.py"     # where this file is on the relay host (home folder)


def relay_label():
    return RELAY.split("@", 1)[-1].split(":", 1)[0] if RELAY else ""


def _relay_call(req, timeout):
    """one SSH call: the request as JSON on stdin, the answer as JSON on stdout. OSError when it fails"""
    target, port = (RELAY.rsplit(":", 1) + ["22"])[:2] if RELAY.count(":") == 1 else (RELAY, "22")
    cmd = ["ssh", "-p", port, "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "StrictHostKeyChecking=accept-new"]
    if RELAY_KEY:
        cmd += ["-i", os.path.expanduser(RELAY_KEY)]
    cmd += [target, "python3", RELAY_FILE, "--relay"]
    try:
        p = subprocess.run(cmd, input=json.dumps(req), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError) as e:
        raise OSError(f"relay {relay_label()}: {type(e).__name__}") from None
    if p.returncode != 0:
        raise OSError(f"relay {relay_label()}: {' '.join((p.stderr or '').split())[:200] or f'exit {p.returncode}'}")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise OSError(f"relay {relay_label()}: no JSON answer ({' '.join(p.stdout.split())[:120]})") from None


def _replay(events, breaker):
    """what happened on the relay host -> our own breaker (ok / no_connect / temp / blocked per host)"""
    if breaker:
        for ev in events or []:
            if ev and ev[0] in ("ok", "no_connect", "temp", "blocked"):
                getattr(breaker, ev[0])(*ev[1:])


def _relay_probe(mx_hosts, emails, helo, mail_from, port, timeout, detail, breaker):
    emails = list(dict.fromkeys(emails))[:MAX_PER_SESSION]
    hosts = [h for h in mx_hosts[:2] if not breaker or breaker.allow(h)]
    if not hosts:
        h = (mx_hosts[:1] or [""])[0]
        return {e: "not_probed" for e in emails}, None, f"{h}: not asked, {breaker.why(h) if breaker else ''}"[:300]
    _wait_turn(hosts[0])                   # the pause between connections to one server is kept HERE (one SSH call each)
    try:
        r = _relay_call({"op": "probe", "mx": hosts, "emails": emails, "helo": helo, "from": mail_from,
                         "port": port, "timeout": timeout}, timeout * 6 + 40)
    except OSError as e:
        return {x: "not_probed" for x in emails}, None, str(e)[:300]   # our relay failed: says nothing about the mailbox
    _replay(r.get("events"), breaker)
    if detail is not None:
        detail.update(r.get("detail") or {})
    res = {e: r.get("res", {}).get(e, "not_probed") for e in emails}
    return res, r.get("catch_all"), (r.get("note") or "")[:300]


def _relay_self_test(mx_hosts, helo, mail_from, port, timeout, breaker):
    try:
        r = _relay_call({"op": "self_test", "mx": mx_hosts[:2], "helo": helo, "from": mail_from, "port": port,
                         "timeout": timeout}, timeout * 3 + 40)
    except OSError as e:
        return "no_connect", relay_label(), str(e)[:300]
    _replay(r.get("events"), breaker)
    return r.get("status", "unknown"), r.get("host", ""), (r.get("words") or "")[:300]


class _Recorder:
    """stands in for the Breaker on the relay host: asks every host it is given, writes down what happened"""
    def __init__(self):
        self.events = []

    def allow(self, host):
        return True

    def why(self, host):
        return ""

    def ok(self, host):
        self.events.append(["ok", host])

    def no_connect(self, host, text):
        self.events.append(["no_connect", host, text])

    def temp(self, host, code, text):
        self.events.append(["temp", host, code, text])

    def blocked(self, host, code, text):
        self.events.append(["blocked", host, code, text])


def relay_main():
    """runs ON the relay host: python3 ~/relay/email_smtp.py --relay  (one JSON request on stdin, one answer out)"""
    req, rec = json.load(sys.stdin), _Recorder()
    if req.get("op") == "probe":
        detail = {}
        res, catch_all, note = probe_domain(req["mx"], req["emails"], req["helo"], req["from"], int(req.get("port", 25)),
                                            float(req.get("timeout", 15.0)), detail, rec)
        out = {"res": res, "catch_all": catch_all, "note": note, "detail": detail}
    elif req.get("op") == "self_test":
        st, host, words = self_test(req["mx"], req["helo"], req["from"], int(req.get("port", 25)),
                                    float(req.get("timeout", 20.0)), rec)
        out = {"status": st, "host": host, "words": words}
    else:
        out = {"error": "unknown op"}
    out["events"] = rec.events
    json.dump(out, sys.stdout)


if __name__ == "__main__" and "--relay" in sys.argv:
    RELAY = ""                             # never relay again from the relay host
    relay_main()
