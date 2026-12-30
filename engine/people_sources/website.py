"""People source: the company's own website (home page + its team / about / leadership / contact pages).

Polite like the Google collect's website visit: robots.txt obeyed, 2 s between pages of one site, at most 8 pages,
our own user-agent. People come from scripts/pilot_enrich.extract_people (JSON-LD Person, "Name - Role" lines,
name headings with a role under them; testimonial / review blocks skipped), and engine/people_names decides what is
a person. Roles it does not know (it was tuned on clinics) are looked up again here with general business titles.
The company's LinkedIn page link, when the site shows one, is kept for the LinkedIn source.
"""
import os
import re
import sys

import common as C
import people_names as PN
from people_sources import person, result

sys.path.insert(0, os.path.join(C.ROOT, "scripts"))
import pilot_enrich as PE  # noqa: E402

KEY = "website"
LABEL = "Company website (team / about pages)"
RUNS_ON = "server"
COUNTRY = ""
NEEDS = []

MAX_PAGES = 8
LINK_WORDS = ["team", "our-team", "leadership", "management", "people", "staff", "board", "directors", "founder",
              "about", "who-we-are", "our-company", "company", "meet", "contact", "practitioner"]

# business titles (the extractor's own list is for clinics)
TITLE_RE = re.compile(
    r"\b((?:(?:senior|junior|lead|chief|deputy|assistant|associate|executive|managing|general|regional|national|"
    r"group|founding|co-?)\s+){0,2}(?:ceo|cfo|coo|cto|cmo|cio|founder|co-founder|owner|director|president|"
    r"vice president|vp|partner|principal|chair(?:man|woman|person)?|manager|head of [a-z&/ ]{3,30}|"
    r"chief [a-z]+ officer|officer|accountant|bookkeeper|lawyer|solicitor|barrister|engineer|architect|designer|"
    r"consultant|advisor|adviser|specialist|coordinator|supervisor|administrator|secretary|treasurer|"
    r"dentist|doctor|physiotherapist|chiropractor|optometrist|pharmacist|veterinarian|vet|nurse|psychologist|"
    r"therapist|counsellor|broker|agent|planner|analyst|developer|chef|owner-operator|proprietor))\b", re.I)
LINKEDIN_CO = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/(?:company|school|showcase)/([^/?#\s]+)", re.I)
NOT_PERSON_WORDS = {"team", "group", "services", "contact", "about", "our", "meet", "staff", "people", "clinic",
                    "centre", "center", "practice", "limited", "ltd", "pty", "inc", "the", "and", "of", "for",
                    "home", "news", "blog", "privacy", "policy", "terms", "book", "online", "welcome", "read",
                    "more", "learn", "click", "here"}


def pick_links(parser, base_url, host):
    """same-site links whose path / text has a team / about word, best words first"""
    scored, seen = [], set()
    for href, text in parser.links:
        url = PE.urldefrag(PE.urljoin(base_url, href.strip()))[0]
        p = PE.urlparse(url)
        if p.scheme not in ("http", "https") or PE.bare_host(url) != host:
            continue
        if p.path.lower().endswith(PE.SKIP_EXT):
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


def title_of(p):
    """the role the extractor found, else a business title in the text next to the name"""
    if p.get("role") and p["role"] != "unknown":
        return p["role"]
    m = TITLE_RE.search(p.get("snippet", "").replace(p.get("name", ""), " "))
    return m.group(1) if m else ""


def looks_like_person(name):
    toks = [t.lower().strip(".,'’") for t in re.sub(r"^(Dr|Prof|Mr|Ms|Mrs|Miss)\.?\s+", "", name).split()]
    return 2 <= len(toks) <= 4 and not any(t in NOT_PERSON_WORDS for t in toks) and PN.parse(name)["is_person"]


def find(company, ctx):
    url = (company.get("website_url") or "").strip()
    if not url:
        return result(status="skipped", detail="no website")
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    fetcher = ctx.setdefault("fetcher", PE.Fetcher())
    try:
        if not fetcher.allowed(url):
            return result(status="skipped", detail="robots.txt does not allow our visit")
        final_url, ctype, html = fetcher.get(url)
    except Exception as e:  # noqa: BLE001 - reported on the item
        return result(status="failed", detail=f"website unreachable: {type(e).__name__}: {e}"[:200])
    host = PE.bare_host(final_url)
    pages = [(final_url, ctype, html)]
    home = PE.PageParser()
    if "html" in ctype.lower():
        home.feed(html)
        home.close()
        low = (" ".join(b["text"] for b in home.blocks) + " " + html[:200_000]).lower()
        if any(ph in low for ph in PE.PARKED_PHRASES):
            return result(status="done", detail="parked domain (for sale)")
        for link in pick_links(home, final_url, host):
            try:
                if fetcher.allowed(link):
                    u, ct, h = fetcher.get(link)
                    if PE.bare_host(u) == host:
                        pages.append((u, ct, h))
            except Exception:  # noqa: BLE001 - one page failing is fine
                pass
    found, linkedin = {}, ""
    for u, ct, h in pages:
        if "html" not in ct.lower():
            continue
        pp = home if u == final_url else PE.PageParser()
        if pp is not home:
            pp.feed(h)
            pp.close()
        for href, _ in pp.links:
            m = LINKEDIN_CO.match(PE.urljoin(u, href.strip()))
            if m and not linkedin and m.group(1).lower() not in ("company", "share", "sharearticle"):
                linkedin = f"https://www.linkedin.com/company/{m.group(1)}/"
        for p in PE.extract_people(pp, u):
            if not looks_like_person(p["name"]):
                continue
            key = re.sub(r"^(dr|prof|mr|ms|mrs|miss)\.?\s+", "", p["name"].lower())
            title = title_of(p)
            if key in found and (found[key]["title"] or not title):
                continue
            found[key] = person(p["name"], title, confidence="medium" if title else "low", evidence_url=u,
                                role_text=p.get("snippet", ""))
    company_update = {"linkedin_url": linkedin, "linkedin_source_url": final_url} if linkedin else {}
    return result(list(found.values()), detail=f"{len(pages)} page{'s' if len(pages) != 1 else ''} read",
                  company=company_update)
