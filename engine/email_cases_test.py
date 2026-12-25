"""Email check, rules v2: about 30 MADE-UP cases through the real code, with a fake DNS (no network, no SMTP, no email
sent, the DNS cache file is not written). Shows input | 10 steps | status | score | main reason, plus what rules v1
said, and marks every case where the result differs from the prediction written below before the first run.

    python engine/email_cases_test.py
"""
import importlib.util
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dns_lookup as D  # noqa: E402
import email_evidence as EE  # noqa: E402
import email_rules as R  # noqa: E402
import email_validate as V  # noqa: E402

# ------------------------------------------------------------------------------------------------ fake DNS
# every domain is invented. MX "." = null MX; "NX" = does not exist; "TIMEOUT" / "SERVFAIL" = no answer
ZONES = {
    "gmail.com": {"MX": ["gmail-smtp-in.l.google.com"]},
    "wattlecreekplumbing.com.au": {"MX": ["mail.wattlecreekplumbing.com.au"]},
    "bluegumbakery.com.au": {"MX": ["bluegumbakery-com-au.mail.protection.outlook.com"]},
    "kauripointdental.co.nz": {"MX": ["mx1.kauripointdental.co.nz"]},
    "pixelfoxstudio.com.au": {"MX": ["mx.pixelfoxstudio.com.au"]},
    "hollowridgeestate.com.au": {"MX": ["mx.sedoparking.com"]},          # parked: mail goes to a parking company
    "nosuchplace-tiles.com.au": "NX",                                   # NXDOMAIN: definitely not there
    "ironbarkjoinery.com.au": {"A": ["192.0.2.10"]},                    # only an A record (RFC 5737 test address)
    "tuatarahostel.nz": {"AAAA": ["2001:db8::25"]},                     # only an AAAA record (RFC 3849 test address)
    "saltbushmotel.com.au": "TIMEOUT",                                  # no answer at all
    "riverstonevet.com.au": "SERVFAIL",                                 # its name servers fail
    "closedshopfront.com.au": {"MX": ["."]},                            # null MX (RFC 7505): takes no mail
    "emptylotdomain.com.au": {},                                        # exists, but no MX, A or AAAA
    "inkwellweb.com.au": {"MX": ["mx.inkwellweb.com.au"]},
    "quietcove-bnb.com.au": "TIMEOUT",                                  # never answers (4 runs over 16 days already)
}
ASKED = Counter()


def fake_query(name, qtype, servers=None, timeouts=None):
    ASKED[(name, qtype)] += 1
    z = ZONES[name]                      # a KeyError here = the test asked for a domain it does not know (no network)
    if z == "NX":
        return 3, []
    if z == "TIMEOUT":
        raise D.DnsError(f"{name} {qtype}: no answer (timeout)", "timeout")
    if z == "SERVFAIL":
        raise D.DnsError(f"{name} {qtype}: server failure", "servfail")
    if qtype == "MX":
        return 0, [("MX", 10, "" if h == "." else h) for h in z.get("MX", [])]
    return 0, [(qtype, 0, ip) for ip in z.get(qtype, [])]


D.query = fake_query
V.save_cache = lambda cache: None        # never touch engine/state's real DNS cache


class FakeRun:
    def update(self, *a, **k):
        pass


def v1_dns(domain):
    """what rules v1 got for the same zone: no AAAA, and a second server failure = 'servfail' (DNS broken)"""
    z = ZONES[domain]
    if z == "NX":
        return "nxdomain"
    if z == "TIMEOUT":
        return "error"
    if z == "SERVFAIL":
        return "servfail"
    mx = z.get("MX", [])
    if mx:
        return "null_mx" if mx == ["."] else "parked" if R.is_parked(mx) else "ok"
    return "no_mx" if z.get("A") else "no_mail"


# ------------------------------------------------------------------------------------------------ made-up pages
def ev(url, html):
    return EE.find_evidence(url, html)


PAGES = (
    ev("https://wattlecreekplumbing.com.au/contact-us",
       '<main><p>Call or <a href="mailto:info@wattlecreekplumbing.com.au">email us</a></p></main>')
    + ev("https://kauripointdental.co.nz/contact",
         '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Dentist",'
         '"email":"reception@kauripointdental.co.nz"}</script><main>Book a check-up</main>')
    + ev("https://harboursidephysio.com.au/",
         '<main>Sports physio</main><footer><p>Website designed by Pixel Fox Studio - web@pixelfoxstudio.com.au</p></footer>')
    + ev("https://emberlanecafe.com.au/services", '<main><p>Questions about the site? web@pixelfoxstudio.com.au</p></main>')
    + ev("https://tidewateryoga.com.au/",
         '<main>Classes</main><footer>Powered by Pixel Fox Studio <a href="mailto:web@pixelfoxstudio.com.au">mail</a></footer>')
    + ev("https://saltbushmotel.com.au/about-us",
         '<main>Family run since 1988</main><div class="site-info">Site by Inkwell Web hello@inkwellweb.com.au</div>')
)


def evidence_of(email, site):
    """like the real path: the site's crawler rows -> one row per email (email_evidence table) -> this email's row"""
    rows = EE.summarise([e for e in PAGES if site and site in e["page_url"]])
    return [r for r in rows if r["email"] == email]


# ------------------------------------------------------------------------------------------------ businesses + cases
BIZ = {  # name, website, people on the site, suburb
    "B1": ("Wattle Creek Plumbing", "wattlecreekplumbing.com.au", [("priya", "naidu")], ["Bellbird"]),
    "B2": ("Kauri Point Dental", "kauripointdental.co.nz", [], []),
    "B3": ("Blue Gum Bakery", "bluegumbakery.com.au", [], []),
    "B4": ("Harbourside Physio", "harboursidephysio.com.au", [], []),
    "B5": ("Ember Lane Cafe", "emberlanecafe.com.au", [], []),
    "B6": ("Tidewater Yoga", "tidewateryoga.com.au", [], []),
    "B7": ("Hollow Ridge Estate", "hollowridgeestate.com.au", [], []),
    "B8": ("Ironbark Joinery", "ironbarkjoinery.com.au", [], []),
    "B9": ("Tuatara Hostel", "tuatarahostel.nz", [], []),
    "B10": ("Saltbush Motel", "saltbushmotel.com.au", [], []),
    "B11": ("Riverstone Vet", "riverstonevet.com.au", [], []),
    "B12": ("Closed Shopfront", "closedshopfront.com.au", [], []),
    "B13": ("Empty Lot Traders", "emptylotdomain.com.au", [], []),
    "B14": ("Nosuch Place Tiles", "nosuchplace-tiles.com.au", [], []),
    "B15": ("Quiet Cove BnB", "quietcove-bnb.com.au", [], []),
}
W, G, O = "website", "website_old", "foursquare"     # source labels: website crawl, Google (old website list), Overture
FB = "meta"                                           # Overture row that came from a Facebook page

# (what it shows, email as found, business or "" for typed, sources, prediction: status written before the first run)
CASES = [
    ("own domain, contact page mailto", "info@wattlecreekplumbing.com.au", "B1", [W], "likely_good"),
    ("first name of a person on the site", "priya@wattlecreekplumbing.com.au", "B1", [W], "likely_good"),
    ("gmail + last name of that person", "naidu.priya88@gmail.com", "B1", [W], "likely_good"),
    ("gmail + business name, only on Facebook", "bluegumbakery@gmail.com", "B3", [FB], "deliverable_unverified"),
    ("gmail + business name, on its own website", "bluegumbakery.orders@gmail.com", "B3", [W], "likely_good"),
    ("gmail alone: no minus", "tradie4521@gmail.com", "B3", [FB], "deliverable_unverified"),
    ("file name", "logo@2x.png", "B3", [W], "invalid"),
    ("glued text", "name@wattlecreekplumbing.com.auimportant", "B1", [W], "invalid"),
    ("glued text (v1 let this one through)", "sales@wattlecreekplumbing.com.auphone", "B1", [W], "invalid"),
    ("template domain", "you@yourdomain.com", "B3", [W], "invalid"),
    ("template name", "john.doe@bluegumbakery.com.au", "B3", [W], "invalid"),
    ("no-reply = do not contact", "noreply@bluegumbakery.com.au", "B3", [W], "suppressed"),
    ("throw-away domain", "bookings@yopmail.com", "B3", [O], "invalid"),
    ("typo gmial.com", "info@gmial.com", "B3", [O], "invalid"),
    ("parked domain = risky", "info@hollowridgeestate.com.au", "B7", [O], "risky"),
    ("domain does not exist", "contact@nosuchplace-tiles.com.au", "B14", [O], "invalid"),
    ("only an A record", "office@ironbarkjoinery.com.au", "B8", [O], "deliverable_unverified"),
    ("only an AAAA record", "info@tuatarahostel.nz", "B9", [O], "deliverable_unverified"),
    ("DNS timeout (simulated)", "bookings@saltbushmotel.com.au", "B10", [O], "unknown"),
    ("DNS server failure (simulated)", "admin@riverstonevet.com.au", "B11", [O], "unknown"),
    ("no DNS answer, 5th run over 16 days", "stay@quietcove-bnb.com.au", "B15", [O], "risky"),
    ("null MX: takes no mail", "orders@closedshopfront.com.au", "B12", [O], "invalid"),
    ("no MX, no address", "info@emptylotdomain.com.au", "B13", [O], "invalid"),
    ("web designer, 'designed by' footer", "web@pixelfoxstudio.com.au", "B4", [W], "risky"),
    ("same designer, plain text", "web@pixelfoxstudio.com.au", "B5", [W], "risky"),
    ("same designer, 'powered by' footer", "web@pixelfoxstudio.com.au", "B6", [W], "risky"),
    ("'site by' credit on 1 site only", "hello@inkwellweb.com.au", "B10", [W], "risky"),
    ("Overture + Google + website agree", "enquiries@kauripointdental.co.nz", "B2", [FB, G, W], "likely_good"),
    ("2 sources agree", "orders@bluegumbakery.com.au", "B3", [O, W], "likely_good"),
    ("JSON-LD on the contact page", "reception@kauripointdental.co.nz", "B2", [W], "likely_good"),
    ("random-looking gmail", "xq7zkw9p@gmail.com", "B3", [FB], "risky"),
    ("one gmail on 2 unrelated businesses", "frontdesk.team@gmail.com", "B2", [O], "risky"),
    ("(its second business)", "frontdesk.team@gmail.com", "B3", [O], "risky"),
    ("typed: gmail", "sam.ortega@gmail.com", "", [], "deliverable_unverified"),
    ("typed: business domain", "sales@wattlecreekplumbing.com.au", "", [], "deliverable_unverified"),
    ("typed: typo gmai.com", "jo.sample@gmai.com", "", [], "invalid"),
    ("typed: domain with only an A record", "pat@ironbarkjoinery.com.au", "", [], "risky"),
]

# ------------------------------------------------------------------------------------------------ run v1 (backup)
B = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_archive", "backups_2026-12-22",
                 "engine_email_rules_before_rules_v2_171343.py")
R1 = None
if os.path.exists(B):
    spec = importlib.util.spec_from_file_location("email_rules_v1", B)
    R1 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R1)


def main():
    # 1. facts (v2 with evidence) + sharing over all business cases
    pairs, pairs1, facts = [], [], []
    for what, raw, b, src, _ in CASES:
        name, site, people, places = BIZ[b] if b else ("", "", [], [])
        email = R.clean(raw)[0]
        f = R.analyse(raw, site, name, places, people, src, evidence_of(email, site))
        facts.append(f)
        if b:
            pairs.append((f, b, site, name))
        if R1 and b:
            pairs1.append((R1.analyse(raw, site, name, places, people, src), b, site, name))
    R.apply_sharing(pairs)
    if R1:
        R1.apply_sharing(pairs1)
    f1_of = {(p[0].raw, p[1]): p[0] for p in pairs1}

    # 2. DNS: every domain once per run (the real dns_phase + lookup on the fake DNS)
    todo = [f.domain for f in facts if f.domain and not f.hard]
    ago = V.iso(V.now() - V.dt.timedelta(days=16))
    cache = {"quietcove-bnb.com.au": {"status": "error", "mx": [], "has_a": None, "error": "timeout", "at": ago,
                                      "fails": 4, "fail_since": ago}}      # 4 runs without an answer, the first 16 days ago
    V.dns_phase(todo, cache, FakeRun(), quiet=True)
    mx_asked = Counter(n for (n, q), c in ASKED.items() if q == "MX" for _ in range(c))

    # 3. score + table
    marks = {"pass": "P", "warn": "W", "fail": "F", "unknown": "?", "skip": "-", "off": "o", "wait": "."}
    rows, surprises = [], []
    for (what, raw, b, src, expect), f in zip(CASES, facts):
        d = cache.get(f.domain) if f.domain and not f.hard else None
        dns = V.dns_of(d)                   # as the checker does (unreachable after the no-answer streak)
        st, pts, why = R.score(f, dns, business=bool(b), published=bool(b))
        steps = "".join(marks[v] for v in R.steps(why, bool(b)).values())
        v1 = ""
        if R1:
            dns1 = {"status": v1_dns(f.domain)} if f.domain and f.domain in ZONES and not f.hard else None
            if b:
                f1 = f1_of[(raw, b)]
                dns1 = dns1 if not f1.hard else None
                v1 = "%s %d" % R1.score(f1, dns1)[:2]
            else:
                f1 = R1.analyse(raw, "", "")
                dns1 = dns1 if not f1.hard else None
                v1 = "%s %d" % R1.unproven(*R1.score_standalone(f1, dns1))[:2]
        note = []
        if f.suggestion:
            note.append(f"suggests {f.suggestion}")
        if d and d["status"] in ("error", "servfail"):
            note.append("asked again every 30 days" if V.unreachable(d) else f"asked again after {V.NO_ANSWER_RETRY_HOURS} h")
        flag = "" if st == expect else f"  <-- predicted {expect}"
        if flag:
            surprises.append((raw, b, expect, st, pts))
        rows.append((len(rows) + 1, raw, b or "typed", what, steps, st, pts, R.main_reason(why, st, bool(b)), v1, "; ".join(note), flag))

    print("Steps: 1 format, 2 spelling, 3 blocklist, 4 template, 5 domain, 6 mail server, 7 mailbox, 8 looks real,")
    print("       9 business, 10 shared.   P pass  W warning  F fail  ? no answer  - not reached  o not tested\n")
    print("| # | input | biz | case | steps 1-10 | status v2 | score | main reason | v1 said | note |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        print("| %d | %s | %s | %s | `%s` | %s | %d | %s | %s | %s%s |" % r)

    print("\nDNS questions per domain in this run (the MX question; A / AAAA only when there is no MX):")
    for dom in sorted({x for x in todo}):
        qs = ", ".join(f"{q} x{ASKED[(dom, q)]}" for q in ("MX", "A", "AAAA") if ASKED[(dom, q)])
        uses = todo.count(dom)
        print(f"  {dom:30} used by {uses} email(s): {qs}   -> {cache[dom]['status']}")
    assert all(c == 1 for c in mx_asked.values()), mx_asked
    print("  every domain was asked once (no second pass in the same run)")
    print("  no-answer streak:", {d: (cache[d].get("fails"), (cache[d].get("fail_since") or "")[:10], "unreachable" if V.unreachable(cache[d]) else "unknown")
                                  for d in ("saltbushmotel.com.au", "riverstonevet.com.au", "quietcove-bnb.com.au")})
    h = lambda n: V.iso(V.now() - V.dt.timedelta(hours=n))
    print("  answer kept (not asked again)?",
          {f"{s} {n} h ago": V.is_fresh({"status": s, "at": h(n)}) for s, n in (("ok", 13), ("error", 1), ("error", 13), ("servfail", 13))})

    print("\nevidence found on the made-up pages:")
    for e in PAGES:
        print(f"  {e['email']:34} {e['method']:7} {e['page_type']:8} credit={e['credit']!s:5} {e['page_url']}")

    print(f"\n{len(rows)} cases, {len(surprises)} different from the prediction")
    for s in surprises:
        print("  surprise:", s)
    print("statuses:", dict(Counter(r[5] for r in rows)))


if __name__ == "__main__":
    main()
