"""
Tiny DNS client, standard Python only (nothing to install): MX and A lookups through the DNS server this PC
already uses. Used by email_validate.py.

    servers: EMAIL_DNS_SERVERS in engine/.env (comma list) if set, else Windows' own servers (registry),
             else /etc/resolv.conf (Linux / Mac)
    polite:  at most RATE questions per second for the whole program (all threads together); each question is
             tried twice, the second time slower (3 s, then 8 s): one check per domain, no second pass
    mail_info(domain) -> {"status": ok | no_mx | null_mx | nxdomain | no_mail, "mx": [hosts, best first], "has_a": bool}
        ok       MX records
        no_mx    no MX, but an A or AAAA address: RFC 5321 section 5.1 says mail then goes to that address
                 ("implicit MX"), so mail may work: a warning, not a fail
        null_mx  RFC 7505 "MX 0 ." : the domain says it takes no email
        nxdomain the name does not exist (a definite answer from DNS)
        no_mail  the name exists, but has no MX and no A / AAAA: nowhere to deliver
    raises DnsError when no server gave an answer: e.kind = "servfail" (the domain's DNS fails) or "timeout"
    (no answer at all). Neither is a "no": the caller stores it as unknown and asks again next run.
"""
import os
import random
import socket
import struct
import threading
import time

QTYPE = {"A": 1, "CNAME": 5, "MX": 15, "AAAA": 28}
RATE = 25               # questions per second, all threads together


class DnsError(Exception):
    def __init__(self, msg, kind="error"):
        super().__init__(msg)
        self.kind = kind        # servfail | timeout | error


def system_servers():
    env = os.environ.get("EMAIL_DNS_SERVERS", "")
    if env.strip():
        return [x.strip() for x in env.split(",") if x.strip()]
    found = []
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                with winreg.OpenKey(k, sub) as s:
                    for name in ("NameServer", "DhcpNameServer"):
                        try:
                            value, _ = winreg.QueryValueEx(s, name)
                        except OSError:
                            continue
                        for x in str(value).replace(",", " ").split():
                            if x not in found:
                                found.append(x)
    except ImportError:
        try:
            with open("/etc/resolv.conf", encoding="utf-8") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) >= 2 and parts[0] == "nameserver" and parts[1] not in found:
                        found.append(parts[1])
        except OSError:
            pass
    return [x for x in found if "." in x and ":" not in x]      # IPv4 only


class _Limiter:
    def __init__(self, per_second):
        self.gap, self.lock, self.next = 1.0 / per_second, threading.Lock(), 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next)
            self.next = at + self.gap
        if at > now:
            time.sleep(at - now)


_limit = _Limiter(RATE)


def _encode(name):
    out = b""
    for label in name.strip(".").split("."):
        b = label.encode("ascii")
        if not 0 < len(b) < 64:
            raise DnsError(f"bad name {name!r}")
        out += bytes([len(b)]) + b
    return out + b"\0"


def _read_name(data, off):
    labels, end, hops = [], None, 0
    while True:
        if off >= len(data):
            raise DnsError("cut-off name")
        n = data[off]
        if n & 0xC0 == 0xC0:                      # compression pointer
            if off + 1 >= len(data):
                raise DnsError("cut-off pointer")
            if end is None:
                end = off + 2
            off = ((n & 0x3F) << 8) | data[off + 1]
            hops += 1
            if hops > 40:
                raise DnsError("pointer loop")
            continue
        if n == 0:
            off += 1
            break
        labels.append(data[off + 1: off + 1 + n].decode("ascii", "replace"))
        off += 1 + n
    return ".".join(labels).lower(), (end if end is not None else off)


def _packet(name, qtype, qid, edns=True):
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 1 if edns else 0)       # recursion desired
    body = _encode(name) + struct.pack(">HH", QTYPE[qtype], 1)
    opt = b"\0" + struct.pack(">HHIH", 41, 1232, 0, 0) if edns else b""            # EDNS0: answers up to 1232 bytes
    return header + body + opt


def _parse(data, qid):
    if len(data) < 12:
        raise DnsError("short answer")
    rid, flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
    if rid != qid:
        raise DnsError("answer id does not match")
    off, answers = 12, []
    try:
        for _ in range(qd):
            _, off = _read_name(data, off)
            off += 4
        for _ in range(an):
            _, off = _read_name(data, off)
            rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[off: off + 10])
            off += 10
            rd = off
            if rtype == 15:
                pref = struct.unpack(">H", data[rd: rd + 2])[0]
                host, _ = _read_name(data, rd + 2)
                answers.append(("MX", pref, host))
            elif rtype == 1 and rdlen == 4:
                answers.append(("A", 0, socket.inet_ntoa(data[rd: rd + 4])))
            elif rtype == 28 and rdlen == 16:
                answers.append(("AAAA", 0, socket.inet_ntop(socket.AF_INET6, data[rd: rd + 16])))
            elif rtype == 5:
                host, _ = _read_name(data, rd)
                answers.append(("CNAME", 0, host))
            off = rd + rdlen
    except struct.error as e:
        raise DnsError(f"bad answer: {e}") from e
    return flags & 0x000F, bool(flags & 0x0200), answers


def _ask_udp(pkt, qid, server, timeout):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(pkt, (server, 53))
        while True:                                        # skip stray packets with another id
            data, _ = s.recvfrom(4096)
            if len(data) >= 2 and struct.unpack(">H", data[:2])[0] == qid:
                return data


def _ask_tcp(pkt, server, timeout):
    with socket.create_connection((server, 53), timeout=timeout) as s:
        s.sendall(struct.pack(">H", len(pkt)) + pkt)
        need = struct.unpack(">H", _recv_all(s, 2))[0]
        return _recv_all(s, need)


def _recv_all(s, n):
    buf = b""
    while len(buf) < n:
        part = s.recv(n - len(buf))
        if not part:
            raise DnsError("connection closed")
        buf += part
    return buf


TIMEOUTS = (3.0, 8.0)   # one check = these tries, each slower than the one before


def query(name, qtype="MX", servers=None, timeouts=TIMEOUTS):
    """(rcode, answers): rcode 0 = ok, 3 = name does not exist. Raises DnsError (kind servfail / timeout) when no
    server gives an answer."""
    servers = servers or SERVERS
    if not servers:
        raise DnsError("no DNS server found (set EMAIL_DNS_SERVERS in engine/.env)")
    last, servfail = "no answer", False
    for timeout in timeouts:
        for server in servers:
            edns = True
            for _attempt in range(2):
                qid = random.randrange(1, 65535)
                pkt = _packet(name, qtype, qid, edns)
                _limit.wait()
                try:
                    rcode, truncated, answers = _parse(_ask_udp(pkt, qid, server, timeout), qid)
                    if truncated:
                        rcode, truncated, answers = _parse(_ask_tcp(pkt, server, timeout), qid)
                except (OSError, DnsError) as e:      # timeout = OSError too
                    last = f"{type(e).__name__}: {e}"
                    break
                if rcode == 1 and edns:               # old server that does not know EDNS: ask again without it
                    edns = False
                    continue
                if rcode in (0, 3):
                    return rcode, answers
                last = {2: "server failure", 5: "refused"}.get(rcode, f"rcode {rcode}")
                servfail = servfail or rcode == 2
                break
    raise DnsError(f"{name} {qtype}: {last}", "servfail" if servfail else "timeout")


def mail_info(domain, timeouts=TIMEOUTS):
    rcode, answers = query(domain, "MX", timeouts=timeouts)
    if rcode == 3:
        return {"status": "nxdomain", "mx": [], "has_a": False}
    mx = sorted((pref, host) for kind, pref, host in answers if kind == "MX")
    if mx:
        if all(host in ("", ".") for _, host in mx):
            return {"status": "null_mx", "mx": [], "has_a": False}            # RFC 7505: "this domain takes no mail"
        return {"status": "ok", "mx": [host for _, host in mx if host], "has_a": True}
    for qtype in ("A", "AAAA"):           # no MX: mail would go to the address of the domain itself (RFC 5321 5.1)
        rcode, answers = query(domain, qtype, timeouts=timeouts)
        if rcode == 3:
            return {"status": "nxdomain", "mx": [], "has_a": False}
        if any(kind == qtype for kind, _, _ in answers):
            return {"status": "no_mx", "mx": [], "has_a": True}
    return {"status": "no_mail", "mx": [], "has_a": False}


SERVERS = system_servers()
