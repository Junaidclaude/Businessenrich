"""
pilot_enrich.py - small, polite PILOT crawler for the websites in new_overture_mental_health.csv.

    python pilot_enrich.py                    -> all websites (resumes: sites already in the CSV are skipped)
    python pilot_enrich.py --limit 10         -> only the first 10 input websites
    python pilot_enrich.py --max-minutes 9    -> stop cleanly (between sites) after ~9 minutes; re-run to continue
    python pilot_enrich.py --summary          -> only print the summary from the CSV

Rules built in:
  * robots.txt is checked for every page (unreachable robots.txt => site skipped as site_error)
  * at least 2 seconds between requests to the same site, 15 s timeout, max 6 pages per site
  * honest User-Agent, plain HTTP GET, no browser, no login, no LinkedIn / social sites
  * only emails that literally appear on the page (mailto:, text, or Cloudflare-encoded on the page);
    nothing is guessed or generated
  * names inside testimonial / review sections are ignored
  * role = role text written next to the name on the page, otherwise "unknown"

Only stdlib is used (no installs). Input file is read-only. Output: pilot_enrich_output.csv
"""

import csv
import json
import os
import random
import re
import socket
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import urllib.robotparser
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, urldefrag

from analyze_places import is_excluded_domain, normalize_domain  # same domain rules as the analysis

# Project folder = the folder above scripts/. Paths below are relative to it, so the script works
# from wherever it is started (folder layout: docs/MOVES.md).
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT = os.path.join(ROOT, "data", "reports", "new_overture_mental_health.csv")
OUTPUT = os.path.join(ROOT, "data", "reports", "pilot_enrich_output.csv")
USER_AGENT = ("pilot-enrich/0.1 (small research pilot checking public practice contact pages; "
              "obeys robots.txt; python-urllib)")
DELAY = 2.0
TIMEOUT = 15
MAX_PAGES = 6
MAX_BYTES = 2_000_000

LINK_WORDS = ["about", "team", "our-team", "people", "staff", "practitioner", "psycholog",
              "counsell", "meet", "contact", "who-we-are"]
SKIP_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".zip", ".doc", ".docx",
            ".mp3", ".mp4", ".ics", ".xml")
SOCIAL_HOSTS = ("linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com")

# an email is 'generic_or_role' if ANY part of its local part (split on . _ - +) is one of these
GENERIC_LOCAL = {"info", "contact", "contactus", "admin", "administration", "hello", "hi", "office",
                 "enquiries", "enquiry", "inquiries", "inquiry", "reception", "frontdesk",
                 "mail", "email", "bookings", "booking", "book", "appointments", "appointment",
                 "rooms", "room", "roomhire", "hire", "support", "sales", "team", "staff",
                 "referrals", "referral", "intake", "accounts", "billing", "finance", "invoices",
                 "practice", "clinic", "help", "service", "services", "privacy", "feedback",
                 "complaints", "noreply", "no-reply", "donotreply", "webmaster", "web", "media",
                 "marketing", "news", "newsletter", "events", "training", "careers", "jobs", "hr",
                 "manager", "admissions", "general", "secretary", "ndis", "medicare"}

# National (and ACT) helpline / crisis numbers removed from phone_on_page. Compared as digits
# after removing a leading 61 and leading 0.
HELPLINES = {
    "131114": "Lifeline 13 11 14",
    "0477131114": "Lifeline text 0477 13 11 14",
    "1300224636": "Beyond Blue 1300 22 4636",
    "1800551800": "Kids Helpline 1800 55 1800",
    "1300659467": "Suicide Call Back Service 1300 659 467",
    "1800737732": "1800RESPECT 1800 737 732",
    "1300789978": "MensLine Australia 1300 78 99 78",
    "1800184527": "QLife 1800 184 527",
    "1800011046": "Open Arms (veterans) 1800 011 046",
    "139276": "13YARN 13 92 76",
    "1300726306": "PANDA 1300 726 306",
    "1800334673": "Butterfly Foundation 1800 33 4673",
    "1800650890": "eheadspace 1800 650 890",
    "1800022222": "healthdirect 1800 022 222",
    "1800250015": "National Alcohol & Other Drug Hotline 1800 250 015",
    "1300858584": "Alcohol and Drug Foundation 1300 85 85 84",
    "1800858858": "Gambling Help 1800 858 858",
    "1800422737": "Carer Gateway 1800 422 737",
    "1800595212": "Medicare Mental Health 1800 595 212",
    "1800629354": "ACT Access Mental Health 1800 629 354 (ACT crisis line)",
    "0262800900": "DVCS ACT (02) 6280 0900 (ACT domestic violence crisis line)",
}

PARKED_PHRASES = ["domain is for sale", "domain may be for sale", "buy this domain",
                  "this domain is parked", "domain parking", "parked free", "parkingcrew",
                  "sedoparking", "hugedomains", "afternic", "dan.com", "make an offer on this domain",
                  "the owner moves the name to your account", "this domain name is available",
                  "domain has expired", "is for sale!"]
BAD_EMAIL_DOMAINS = ("example.com", "sentry.io", "wixpress.com", "sentry-next.wixpress.com",
                     "domain.com", "email.com", "yourdomain.com")

ROLE_WORDS = [
    "clinical psychologist", "psychologist", "psychiatrist", "psychotherapist", "counsellor",
    "counselor", "therapist", "hypnotherapist", "social worker", "mental health nurse",
    "occupational therapist", "art therapist", "family therapist", "coach",
    "co-founder", "founder", "director", "principal", "owner", "practice manager", "manager",
    "clinical lead", "registrar", "ceo", "chief executive", "nurse", "dietitian",
]
ROLE_RE = re.compile(
    r"((?:(?:senior|principal|clinical|registered|provisional|accredited|counselling|"
    r"educational|developmental|forensic|health|child|couples?|family|managing|founding|"
    r"practice|lead|consultant|general|mental health)\s+){0,3}(?:"
    + "|".join(re.escape(w) for w in sorted(ROLE_WORDS, key=len, reverse=True)) + r"))",
    re.I)

TOK = r"(?:Mc|Mac|O[’'])?[A-Z][a-z]+(?:[’'\-][A-Z]?[a-z]+)?"  # also McMillan, MacDonald, O’Dea, Smith-Jones
NAME = rf"(?:(?:Dr|Prof|Mr|Ms|Mrs|Miss)\.?\s+)?{TOK}(?:\s+{TOK}){{1,2}}"
TITLED = rf"(?:Dr|Prof)\.?\s+{TOK}(?:\s+{TOK}){{0,2}}"

STOP_TOKENS = {
    "About", "Contact", "Our", "Team", "Book", "Booking", "Services", "Service", "Mental",
    "Health", "Canberra", "Psychology", "Psychologist", "Psychologists", "Counselling",
    "Counseling", "Clinic", "Centre", "Center", "Privacy", "Policy", "Home", "Read", "More",
    "Learn", "Welcome", "Australia", "Australian", "Street", "Road", "Avenue", "Monday",
    "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "January", "February",
    "March", "April", "May", "June", "July", "August", "September", "October", "November",
    "December", "Medicare", "Telehealth", "Appointment", "Appointments", "Online", "Click",
    "Here", "Terms", "Therapy", "Wellbeing", "Practice", "Group", "Pty", "Ltd", "Free", "Call",
    "Email", "Phone", "Level", "Suite", "Meet", "The", "And", "For", "With", "Your", "You",
    "We", "Get", "In", "Touch", "Find", "Out", "Contact", "Make", "An", "Now", "Today", "New",
    "Clients", "Client", "Fees", "Rebates", "Referral", "Referrals", "Resources", "Blog",
    "News", "Events", "Copyright", "All", "Rights", "Reserved", "Website", "Site", "Map",
    "Capital", "Territory", "Belconnen", "Woden", "Tuggeranong", "Gungahlin", "Phillip",
    "Deakin", "Barton", "Braddon", "Civic", "City", "North", "South", "East", "West",
    "Professional", "Wellness", "Care", "Support", "Family", "Child", "Children", "Adult",
    "Adults", "Couples", "Anxiety", "Depression", "Trauma", "Clinical", "Registered",
    "Principal", "Director", "Founder", "Owner", "Manager", "Hypnotherapy", "Life", "Coaching",
    "Program", "Programs", "Session", "Sessions", "Initial", "Consultation", "Ndis", "NDIS",
    "Hours", "Open", "Closed", "Parking", "Location", "Locations", "Office", "Head", "Inner",
    "Strength", "Battle", "Within", "Speak", "Easy", "Remedy", "Reflection", "Transitions",
    "Unlimited", "Solutions", "Pilotage", "Practitioner", "Practitioners", "Information",
    "Directors", "Managers", "Staff", "Frontline", "Profile", "Biography", "Bio", "Qualifications",
}
TESTIMONIAL_ATTR = re.compile(r"testimonial|review|quote|feedback|client", re.I)
TESTIMONIAL_WORDS = re.compile(r"\b(testimonials?|reviews?|said)\b", re.I)
CLIENT_WORD = re.compile(r"\bclients?\b", re.I)
QUOTE_MARK = re.compile(r"[“”\"]")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(
    r"(?:\+61[\s\-]?\(?0?\)?[\s\-]?[2-478](?:[\s\-]?\d){8}"
    r"|\(?0[2-478]\)?(?:[\s\-]?\d){8}"
    r"|1[38]00(?:[\s\-]?\d){6}"
    r"|13[\s\-]?\d{2}[\s\-]?\d{2})")

BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "section",
              "article", "header", "footer", "br", "tr", "dd", "dt", "figcaption", "blockquote",
              "address", "span", "strong", "b", "a"}
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "strong", "b"}


# ---------------------------------------------------------------- HTML parsing
class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.mailtos, self.tels, self.cf_emails, self.jsonld = [], [], [], [], []
        self.blocks = []          # list of dicts: text, tag, skip
        self._buf, self._stack = [], []
        self._a_href, self._a_text = None, []
        self._in_script = self._in_style = self._in_jsonld = False
        self._script_buf = []

    def _skip_ctx(self):
        return any(s for _, s in self._stack)

    def _flush(self, tag):
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        if text:
            self.blocks.append({"text": text, "tag": tag, "skip": self._skip_ctx()})
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script":
            self._in_script = True
            self._in_jsonld = (a.get("type") or "").lower() == "application/ld+json"
            self._script_buf = []
            return
        if tag == "style":
            self._in_style = True
            return
        if tag in BLOCK_TAGS:
            self._flush(self._stack[-1][0] if self._stack else "div")
        attr_text = " ".join(str(a.get(k) or "") for k in ("class", "id"))
        if tag not in ("br",):
            self._stack.append((tag, bool(TESTIMONIAL_ATTR.search(attr_text)) or tag == "blockquote"))
        if a.get("data-cfemail"):
            self.cf_emails.append(a["data-cfemail"])
        if tag == "a":
            href = a.get("href") or ""
            m = re.search(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]+)", href)
            if m:
                self.cf_emails.append(m.group(1))
            if href.lower().startswith("mailto:"):
                self.mailtos.append(href[7:].split("?")[0])
            elif href.lower().startswith("tel:"):
                self.tels.append(href[4:])
            else:
                self._a_href, self._a_text = href, []

    def handle_endtag(self, tag):
        if tag == "script":
            if self._in_jsonld:
                self.jsonld.append("".join(self._script_buf))
            self._in_script = self._in_jsonld = False
            return
        if tag == "style":
            self._in_style = False
            return
        if tag == "a" and self._a_href is not None:
            self.links.append((self._a_href, " ".join(self._a_text).strip()))
            self._a_href = None
        if tag in BLOCK_TAGS:
            self._flush(tag)
        # pop up to and including the matching tag
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_data(self, data):
        if self._in_script:
            if self._in_jsonld:
                self._script_buf.append(data)
            return
        if self._in_style:
            return
        self._buf.append(data)
        if self._a_href is not None:
            self._a_text.append(data)

    def close(self):
        super().close()
        self._flush("div")


def decode_cfemail(hexstr):
    try:
        key = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i:i + 2], 16) ^ key) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


# ---------------------------------------------------------------- fetching
class Fetcher:
    def __init__(self):
        self.last_request = {}
        self.robots = {}

    def _wait(self, host):
        last = self.last_request.get(host)
        if last is not None:
            gap = time.monotonic() - last
            if gap < DELAY:
                time.sleep(DELAY - gap)
        self.last_request[host] = time.monotonic()

    def get(self, url):
        host = urlparse(url).netloc.lower()
        self._wait(host)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                                   "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            final_url = resp.geturl()
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(MAX_BYTES)
            charset = resp.headers.get_content_charset() or "utf-8"
        return final_url, ctype, raw.decode(charset, errors="replace")

    def robots_for(self, url):
        """Returns a RobotFileParser, or raises if robots.txt could not be fetched (network error)."""
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base in self.robots:
            return self.robots[base]
        rp = urllib.robotparser.RobotFileParser()
        robots_url = base + "/robots.txt"
        self._wait(p.netloc.lower())
        req = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                rp.parse(resp.read(500_000).decode("utf-8", errors="replace").splitlines())
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                rp.disallow_all = True
            else:                      # 404 and other 4xx/5xx: no rules => allowed
                rp.allow_all = True
        self.robots[base] = rp
        return rp

    def allowed(self, url):
        return self.robots_for(url).can_fetch(USER_AGENT, url)


# ---------------------------------------------------------------- extraction
def bare_host(url):
    h = urlparse(url).netloc.lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def clean_email(e):
    e = e.strip().strip(".,;:").lower()
    if not EMAIL_RE.fullmatch(e):
        return ""
    if re.search(r"\.(png|jpe?g|gif|webp|svg)$", e) or any(e.endswith("@" + d) or e.endswith("." + d) for d in BAD_EMAIL_DOMAINS):
        return ""
    return e


def is_generic(email):
    parts = re.split(r"[._\-+]", email.split("@")[0])
    return any(p in GENERIC_LOCAL for p in parts)


def _letters(s):
    s = unicodedata.normalize("NFKD", s)
    return re.sub(r"[^a-z]", "", s.encode("ascii", "ignore").decode().lower())


def email_type(email, people_names):
    """'generic_or_role', 'named_match' (local part contains first or last name of a person found
    on the same site) or 'other_unclassified'."""
    if is_generic(email):
        return "generic_or_role"
    local = _letters(email.split("@")[0])
    for name in people_names:
        toks = re.sub(r"^(Dr|Prof|Mr|Ms|Mrs|Miss)\.?\s+", "", name).split()
        for t in {toks[0], toks[-1]} if toks else set():
            t = _letters(t)
            if len(t) >= 3 and t in local:
                return "named_match"
    return "other_unclassified"


def phone_digits(p):
    d = re.sub(r"\D", "", p)
    if d.startswith("61"):
        d = d[2:]
    return d.lstrip("0")


HELPLINE_KEYS = {k.lstrip("0") for k in HELPLINES}


def is_helpline(p):
    return phone_digits(p) in HELPLINE_KEYS


def valid_name(name):
    tokens = re.sub(r"^(Dr|Prof|Mr|Ms|Mrs|Miss)\.?\s+", "", name).split()
    titled = name != " ".join(tokens)
    if not tokens or (len(tokens) < 2 and not titled):
        return False
    if any(t.endswith(("’s", "'s")) for t in tokens):  # possessive, e.g. "Capability’s Directors"
        return False
    return not any(t in STOP_TOKENS for t in tokens)


def find_role(text):
    m = ROLE_RE.search(text)
    return m.group(1).strip() if m else ""


def snippet(text, start, end):
    s = max(0, start - 50)
    return text[s:s + 150]


def block_is_testimonial(b):
    t = b["text"]
    if b["skip"] or TESTIMONIAL_WORDS.search(t):
        return True
    # "client" only counts as a testimonial sign when the block also looks like a quote
    return bool(CLIENT_WORD.search(t) and QUOTE_MARK.search(t))


def extract_people(parser, page_url):
    people = []  # dicts: name, role, snippet, page_url
    blocks = parser.blocks

    def add(name, role, snip):
        name = re.sub(r"\s+", " ", name).strip()
        if valid_name(name):
            people.append({"name": name, "role": role or "unknown", "snippet": snip[:150],
                           "page_url": page_url})

    # JSON-LD Person / Organization (founder, employee, member)
    def walk(obj):
        if isinstance(obj, list):
            for x in obj:
                walk(x)
        elif isinstance(obj, dict):
            types = obj.get("@type")
            types = types if isinstance(types, list) else [types]
            if "Person" in types and isinstance(obj.get("name"), str):
                add(obj["name"], obj.get("jobTitle") if isinstance(obj.get("jobTitle"), str) else "",
                    "JSON-LD Person: " + json.dumps({k: obj.get(k) for k in ("name", "jobTitle")})[:130])
            for key in ("founder", "employee", "member", "author"):
                if key in obj:
                    val = obj[key]
                    for v in (val if isinstance(val, list) else [val]):
                        if isinstance(v, dict) and isinstance(v.get("name"), str) and v.get("@type", "Person") == "Person":
                            role = v.get("jobTitle") if isinstance(v.get("jobTitle"), str) else ("founder" if key == "founder" else "")
                            add(v["name"], role, f"JSON-LD {key}: {v['name']}")
            for v in obj.values():
                if isinstance(v, (dict, list)):
                    walk(v)

    for raw in parser.jsonld:
        try:
            walk(json.loads(raw))
        except (json.JSONDecodeError, TypeError):
            pass

    name_role = re.compile(rf"({NAME})\s*(?:,|–|—|-|\||:|\()\s*(?:a\s+|an\s+|our\s+)?(.{{0,60}})")
    # only the role part ignores case; the name part must stay Capitalised
    role_name = re.compile(rf"(?i:({ROLE_RE.pattern}))\s*(?::|–|—|-|,)?\s*({NAME})")
    intro = re.compile(rf"(?:I am|I'm|I’m|My name is)\s+({NAME})")
    titled = re.compile(TITLED)

    for i, b in enumerate(blocks):
        if block_is_testimonial(b):
            continue
        t = b["text"]
        if len(t) > 1500:
            t = t[:1500]
        found_here = set()
        for m in name_role.finditer(t):
            role = find_role(m.group(2))
            if role:
                add(m.group(1), role, snippet(t, m.start(), m.end()))
                found_here.add(m.group(1))
        for m in role_name.finditer(t):
            nm = m.groups()[-1]
            if nm not in found_here:
                add(nm, find_role(m.group(1)), snippet(t, m.start(), m.end()))
                found_here.add(nm)
        for m in intro.finditer(t):
            if m.group(1) not in found_here:
                role = find_role(t[m.end():m.end() + 100])
                add(m.group(1), role, snippet(t, m.start(), m.end()))
                found_here.add(m.group(1))
        # heading that is just a name, with a short role line right after it
        if b["tag"] in HEADING_TAGS and re.fullmatch(NAME, t) and t not in found_here:
            nxt = [x for x in blocks[i + 1:i + 3] if not block_is_testimonial(x)]
            role = ""
            for x in nxt:
                if len(x["text"]) <= 80:
                    role = find_role(x["text"])
                    if role:
                        break
            if role:
                add(t, role, (t + " — " + nxt[0]["text"])[:150])
                found_here.add(t)
        for m in titled.finditer(t):
            nm = m.group(0)
            if not any(nm in f or f in nm for f in found_here):
                add(nm, find_role(t[m.end():m.end() + 60]), snippet(t, m.start(), m.end()))
                found_here.add(nm)
    return people


def extract_contacts(parser, html):
    emails = []
    for e in parser.mailtos + [decode_cfemail(h) for h in parser.cf_emails] + EMAIL_RE.findall(
            " ".join(b["text"] for b in parser.blocks)):
        ce = clean_email(e)
        if ce and ce not in emails:
            emails.append(ce)
    phones = []
    text = " ".join(b["text"] for b in parser.blocks) + " " + " ".join(parser.tels)
    for p in PHONE_RE.findall(text):
        p = re.sub(r"\s+", " ", p).strip()
        digits = re.sub(r"\D", "", p)
        if digits and not is_helpline(p) and digits not in [re.sub(r"\D", "", x) for x in phones]:
            phones.append(p)
    return emails, phones


def pick_links(parser, base_url, site_host):
    scored = []
    seen = set()
    for href, text in parser.links:
        url = urldefrag(urljoin(base_url, href.strip()))[0]
        p = urlparse(url)
        if p.scheme not in ("http", "https") or bare_host(url) != site_host:
            continue
        if p.path.lower().endswith(SKIP_EXT) or any(s in p.netloc for s in SOCIAL_HOSTS):
            continue
        key = url.rstrip("/").lower()
        if key in seen or key == base_url.rstrip("/").lower():
            continue
        hay = (p.path + " " + text).lower()
        for rank, w in enumerate(LINK_WORDS):
            if w in hay:
                scored.append((rank, url))
                seen.add(key)
                break
    scored.sort()
    return [u for _, u in scored[:MAX_PAGES - 1]]


# ---------------------------------------------------------------- per site
COLUMNS = ["overture_name", "website", "page_url", "person_name", "role", "email_on_page",
           "email_type", "phone_on_page", "phone_matches_overture", "evidence_snippet", "status"]


def visible_text_len(parser):
    return sum(len(b["text"]) for b in parser.blocks)


def crawl_site(fetcher, website):
    """Crawls one site. Returns dict(status, pages, people, page_contacts, all_emails, notes, final_url)."""
    res = {"status": "", "pages": 0, "people": [], "page_contacts": {}, "all_emails": [],
           "notes": [], "final_url": website, "detail": ""}
    try:
        if not fetcher.allowed(website):
            res.update(status="blocked_by_robots", detail="robots.txt disallows this page for our user-agent")
            return res
        final_url, ctype, html = fetcher.get(website)
    except Exception as e:  # noqa: BLE001 - every failure is reported in the output, not hidden
        res.update(status="site_error", detail=f"{type(e).__name__}: {e}"[:150])
        return res

    res["final_url"] = final_url
    site_host = bare_host(final_url)
    pages = [(final_url, ctype, html)]
    p0 = PageParser()
    if "html" in ctype.lower():
        p0.feed(html)
        p0.close()

    low = (" ".join(b["text"] for b in p0.blocks) + " " + html[:200_000]).lower()
    hit = next((ph for ph in PARKED_PHRASES if ph in low), None)
    if hit:
        res.update(status="parked_domain", pages=1, detail=f"homepage contains: '{hit}'")
        return res
    home_text_len = visible_text_len(p0)
    home_scripts = html.lower().count("<script")

    if "html" in ctype.lower():
        for link in pick_links(p0, final_url, site_host):
            try:
                if not fetcher.allowed(link):
                    res["notes"].append(f"robots-skip {link}")
                    continue
                u, ct, h = fetcher.get(link)
                if bare_host(u) == site_host:
                    pages.append((u, ct, h))
            except Exception as e:  # noqa: BLE001
                res["notes"].append(f"sub-page error {type(e).__name__} {link}")

    seen = {}
    for u, ct, h in pages:
        if "html" not in ct.lower():
            continue
        pp = PageParser()
        pp.feed(h)
        pp.close()
        emails, phones = extract_contacts(pp, h)
        res["page_contacts"][u] = (emails, phones)
        res["all_emails"] += [e for e in emails if e not in res["all_emails"]]
        for person in extract_people(pp, u):
            key = re.sub(r"^(dr|prof|mr|ms|mrs|miss)\.?\s+", "", person["name"].lower())
            if key in seen:
                if seen[key]["role"] == "unknown" and person["role"] != "unknown":
                    seen[key].update(role=person["role"], snippet=person["snippet"], page_url=person["page_url"])
                continue
            seen[key] = person
            res["people"].append(person)

    res["pages"] = len(pages)
    if res["people"]:
        res["status"] = "found"
    elif home_text_len < 400 and home_scripts >= 5:
        res["status"] = "possible_js_rendered"
        res["detail"] = f"homepage visible text {home_text_len} chars, {home_scripts} <script> tags, no names found"
    else:
        res["status"] = "no_person_found"
        res["detail"] = f"{len(pages)} page(s) read, no person name found"
    return res


def build_rows(name, website, overture_phones, res):
    ov9 = {re.sub(r"\D", "", p)[-9:] for p in overture_phones if len(re.sub(r"\D", "", p)) >= 9}
    names = [p["name"] for p in res["people"]]

    def phone_match(phones):
        return "true" if any(re.sub(r"\D", "", p)[-9:] in ov9 for p in phones) else "false"

    def row(page_url, emails, phones, **kw):
        r = {"overture_name": name, "website": website, "page_url": page_url, "person_name": "",
             "role": "", "email_on_page": "; ".join(emails),
             "email_type": "; ".join(email_type(e, names) for e in emails),
             "phone_on_page": "; ".join(phones), "phone_matches_overture": phone_match(phones),
             "evidence_snippet": "", "status": res["status"]}
        r.update(kw)
        return r

    if res["people"]:
        return [row(p["page_url"], *res["page_contacts"].get(p["page_url"], ([], [])),
                    person_name=p["name"], role=p["role"], evidence_snippet=p["snippet"])
                for p in res["people"]]
    all_emails, all_phones = [], []
    for emails, phones in res["page_contacts"].values():
        all_emails += [e for e in emails if e not in all_emails]
        all_phones += [p for p in phones if p not in all_phones]
    return [row(res["final_url"], all_emails, all_phones, evidence_snippet=res["detail"])]


# ---------------------------------------------------------------- summary
def error_type(detail):
    d = detail or ""
    if "getaddrinfo" in d:
        return "DNS"
    if "SSL" in d or "CERTIFICATE" in d or "handshake" in d:
        return "SSL"
    m = re.search(r"HTTP Error (\d+)", d)
    if m:
        return f"HTTP {m.group(1)}"
    if "timed out" in d.lower():
        return "timeout"
    return "other"


def role_category(role):
    r = (role or "").lower()
    if r in ("", "unknown"):
        return "unknown"
    if re.search(r"owner|founder|director|\bceo\b|chief executive", r):
        return "owner/founder/director"
    if re.search(r"psycholog|psychiatr|counsel|therap|social worker|nurse|coach|dietitian|registrar|clinical lead", r):
        return "practitioner"
    return "other"


def print_summary():
    with open(OUTPUT, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    by_site = {}
    for r in rows:
        by_site.setdefault(normalize_domain(r["website"]), []).append(r)
    site_status = {d: rs[0]["status"] for d, rs in by_site.items()}
    st = list(site_status.values())
    print("\n================ SUMMARY (from the whole CSV) ================")
    print(f"input rows in CSV:                     {len({(r['overture_name'], r['website']) for r in rows})}")
    print(f"unique sites:                          {len(st)}")
    print(f"  fetched OK (found/no_person/js/parked): {sum(1 for s in st if s in ('found', 'no_person_found', 'possible_js_rendered', 'parked_domain'))}")
    for s in ("found", "no_person_found", "possible_js_rendered", "parked_domain", "blocked_by_robots", "site_error"):
        print(f"  {s:<22} {st.count(s)}")
    people = {}
    for d, rs in by_site.items():
        for r in rs:
            if r["status"] == "found":
                people[(d, r["person_name"])] = r
    role_sites = {d for (d, _), r in people.items() if r["role"] != "unknown"}
    print(f"sites with at least one person:        {st.count('found')}")
    print(f"sites with a role stated on the page:  {len(role_sites)}")
    print(f"unique people:                         {len(people)}")
    for cat, c in Counter(role_category(r["role"]) for r in people.values()).most_common():
        print(f"  {cat:<24} {c}")
    etypes = {}
    for d, rs in by_site.items():
        for r in rs:
            for e, t in zip([x for x in r["email_on_page"].split("; ") if x],
                            [x for x in r["email_type"].split("; ") if x]):
                etypes[(d, e)] = t
    print(f"unique emails (per site):              {len(etypes)}")
    for t in ("named_match", "generic_or_role", "other_unclassified"):
        print(f"  {t:<24} {sum(1 for v in etypes.values() if v == t)}")
    print(f"sites with a named_match email:        {len({d for (d, _), t in etypes.items() if t == 'named_match'})}")
    pm = sum(1 for rs in by_site.values() if any(r["phone_matches_overture"] == "true" for r in rs))
    print(f"sites where a page phone matches the Overture phone: {pm}")

    unreachable = {d: rs[0] for d, rs in by_site.items() if rs[0]["status"] == "site_error"}
    print(f"\nsites still UNREACHABLE (site_error): {len(unreachable)}")
    for typ, c in Counter(error_type(r["evidence_snippet"]) for r in unreachable.values()).most_common():
        print(f"  {typ:<10} {c}")
    for d, r in sorted(unreachable.items(), key=lambda kv: error_type(kv[1]["evidence_snippet"])):
        print(f"   - [{error_type(r['evidence_snippet'])}] {d} | {r['evidence_snippet'][:110]}")

    uniq, keys = [], set()
    for r in rows:
        k = (r["person_name"], r["page_url"], r["status"])
        if k not in keys:
            keys.add(k)
            uniq.append(r)
    print("\n15 random rows (seed 42):")
    for r in random.Random(42).sample(uniq, min(15, len(uniq))):
        print(f" - [{r['status']}] {r['overture_name']} | person={r['person_name'] or '-'} | role={r['role'] or '-'}")
        print(f"     page={r['page_url']}")
        print(f"     email={r['email_on_page'] or '-'}  [{r['email_type'] or '-'}]")
        print(f"     phone={r['phone_on_page'] or '-'}  (matches Overture: {r['phone_matches_overture']})")
        print(f"     evidence: {r['evidence_snippet']}")


# ---------------------------------------------------------------- retry DNS failures
DNS_TEST_HOSTS = ["google.com", "cloudflare.com", "capitalclinicalpsychology.com", "remedytherapy.com.au"]


def dns_test():
    ok = True
    for h in DNS_TEST_HOSTS:
        try:
            socket.getaddrinfo(h, 443)
            print(f"   DNS ok    {h}")
        except OSError as e:
            print(f"   DNS FAIL  {h}: {e}")
            ok = False
    return ok


def input_phones():
    """(overture_name, website) -> Overture phone list, from the input CSV."""
    with open(INPUT, encoding="utf-8-sig", newline="") as fh:
        records = list(csv.DictReader(fh))
    m = {}
    for r in records:
        for w in (r.get("website") or "").split(";"):
            w = w.strip()
            d = normalize_domain(w)
            if d and not is_excluded_domain(d):
                site = w if w.startswith("http") else "http://" + w
                m[(r["name"], site)] = [p.strip() for p in (r.get("phone") or "").split(";") if p.strip()]
                break
    return m


def retry_dns_errors():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("DNS test before crawling:")
    if not dns_test():
        print("STOP: DNS lookups are failing right now. Nothing was changed. Try again later.")
        sys.exit(4)

    with open(OUTPUT, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != COLUMNS:
            print(f"STOP: unexpected columns in {OUTPUT}: {reader.fieldnames}")
            sys.exit(2)
        rows = list(reader)
    retry = [r for r in rows if r["status"] == "site_error" and "getaddrinfo" in r["evidence_snippet"]
             and "[retried]" not in r["evidence_snippet"]]  # each domain is retried only once
    keep = [r for r in rows if r not in retry]
    print(f"\nrows in CSV: {len(rows)}   DNS-error rows to retry: {len(retry)}   rows kept unchanged: {len(keep)}")
    if not retry:
        print("Nothing to retry.")
        print_summary()
        return

    # rewrite the CSV with only the kept rows; retried rows are appended one site at a time
    with open(OUTPUT, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(keep)

    phones = input_phones()
    fetcher = Fetcher()
    crawled = {}          # domain -> rows (each domain is tried only once in this run)
    consecutive_dns = 0
    max_min = float(sys.argv[sys.argv.index("--max-minutes") + 1]) if "--max-minutes" in sys.argv else None
    start = time.monotonic()
    for n, old in enumerate(retry, 1):
        if max_min and (time.monotonic() - start) / 60 > max_min:
            rest = retry[n - 1:]
            with open(OUTPUT, "a", encoding="utf-8", newline="") as fh:  # untried rows back unchanged
                csv.DictWriter(fh, fieldnames=COLUMNS).writerows(rest)
            print(f"\n--max-minutes reached: stopped cleanly. {len(rest)} untried row(s) put back unchanged; "
                  f"re-run the same command to continue with them.")
            break
        name, site = old["overture_name"], old["website"]
        dom = normalize_domain(site)
        if dom in crawled:
            src = crawled[dom]
            rows_out = [dict(r, overture_name=name, website=site) for r in src]
            line = f"{rows_out[0]['status']:<21} (same domain as earlier row - reused, not fetched)"
        else:
            res = crawl_site(fetcher, site)
            if res["status"] == "site_error":
                res["detail"] = (res["detail"][:138] + " [retried]")  # marks: already retried once
            rows_out = build_rows(name, site, phones.get((name, site), []), res)
            crawled[dom] = rows_out
            extra = f"  detail={res['detail'][:70]}" if res["status"] == "site_error" else ""
            line = f"{res['status']:<21} people={len(res['people'])}  pages={res['pages']}{extra}"
            if res["status"] == "site_error" and "getaddrinfo" in res["detail"]:
                consecutive_dns += 1
            else:
                consecutive_dns = 0
        with open(OUTPUT, "a", encoding="utf-8", newline="") as fh:
            csv.DictWriter(fh, fieldnames=COLUMNS).writerows(rows_out)
        print(f"[{n:>2}/{len(retry)}] {line}  {site}", flush=True)
        if consecutive_dns >= 3:
            rest = retry[n:]
            with open(OUTPUT, "a", encoding="utf-8", newline="") as fh:  # put untried rows back unchanged
                csv.DictWriter(fh, fieldnames=COLUMNS).writerows(rest)
            print(f"\nSTOP: 3 DNS errors in a row. Progress saved; {len(rest)} untried row(s) were put back "
                  f"unchanged. Not retrying in a loop.")
            break
    print_summary()


# ---------------------------------------------------------------- main
def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--summary" in sys.argv:
        print_summary()
        return
    if "--retry-dns-errors" in sys.argv:
        retry_dns_errors()
        return
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    max_min = float(sys.argv[sys.argv.index("--max-minutes") + 1]) if "--max-minutes" in sys.argv else None

    with open(INPUT, encoding="utf-8-sig", newline="") as fh:
        records = list(csv.DictReader(fh))
    targets = []
    for r in records:
        for w in (r.get("website") or "").split(";"):
            w = w.strip()
            d = normalize_domain(w)
            if d and not is_excluded_domain(d):
                phones = [p.strip() for p in (r.get("phone") or "").split(";") if p.strip()]
                targets.append((r["name"], w if w.startswith("http") else "http://" + w, phones))
                break
    if limit:
        targets = targets[:limit]

    # resume: read what is already saved
    done_keys, domain_rows = set(), {}
    exists = False
    try:
        with open(OUTPUT, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != COLUMNS:
                print(f"STOP: {OUTPUT} exists but has different columns: {reader.fieldnames}")
                sys.exit(2)
            for r in reader:
                exists = True
                done_keys.add((r["overture_name"], r["website"]))
                domain_rows.setdefault(normalize_domain(r["website"]), []).append(r)
    except FileNotFoundError:
        pass
    if not exists:
        with open(OUTPUT, "w", encoding="utf-8-sig", newline="") as fh:
            csv.DictWriter(fh, fieldnames=COLUMNS).writeheader()

    todo = [t for t in targets if (t[0], t[1]) not in done_keys]
    print(f"input rows: {len(records)}   with own website: {len(targets)}   already done: "
          f"{len(targets) - len(todo)}   to do now: {len(todo)}")
    print(f"delay={DELAY}s  timeout={TIMEOUT}s  max pages/site={MAX_PAGES}")
    print(f"User-Agent: {USER_AGENT}")
    print("helpline numbers removed from phone_on_page:")
    for v in HELPLINES.values():
        print(f"   {v}")
    print()

    fetcher = Fetcher()
    start = time.monotonic()
    for n, (name, site, ov_phones) in enumerate(todo, 1):
        if max_min and (time.monotonic() - start) / 60 > max_min:
            print(f"\n--max-minutes {max_min} reached: stopped cleanly between sites. "
                  f"{len(todo) - n + 1} left - re-run the same command to continue.")
            break
        dom = normalize_domain(site)
        if dom in domain_rows:  # domain already crawled for another Overture record: reuse, no fetch
            src = domain_rows[dom]
            ov9 = {re.sub(r"\D", "", p)[-9:] for p in ov_phones if len(re.sub(r"\D", "", p)) >= 9}
            rows = [dict(r, overture_name=name, website=site,
                         phone_matches_overture="true" if any(re.sub(r"\D", "", p)[-9:] in ov9
                                                              for p in r["phone_on_page"].split("; ") if p) else "false")
                    for r in src]
            line = f"{rows[0]['status']:<21} people={sum(1 for r in rows if r['status'] == 'found')}  (same domain as earlier row - reused, not fetched)"
        else:
            res = crawl_site(fetcher, site)
            rows = build_rows(name, site, ov_phones, res)
            domain_rows[dom] = rows
            extra = f"  notes={len(res['notes'])}" if res["notes"] else ""
            line = f"{res['status']:<21} people={len(res['people'])}  pages={res['pages']}{extra}"
        with open(OUTPUT, "a", encoding="utf-8", newline="") as fh:  # saved after EACH site
            csv.DictWriter(fh, fieldnames=COLUMNS).writerows(rows)
        print(f"[{n:>2}/{len(todo)}] {line}  {site}", flush=True)

    print_summary()


if __name__ == "__main__":
    main()
