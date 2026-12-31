"""People source: the company's LinkedIn page, "People" tab, in YOUR Chrome with YOUR LinkedIn login (runs on the PC).

  * opens <company page>/people/ (the employees list) and reads how many people LinkedIn lists for the company
    ("1,234 associated members"), its size ("51-200 employees") and the link behind that size: LinkedIn's people
    search for the company's employees (the list you get when you click "51-200 employees")
  * that employees list, page by page (10 people a page): everyone for a small company (under BIG members, at most
    SEARCH_PAGES pages); for a big one only its decision makers (owner, founder, director, CEO, manager, head,
    partner, principal), typed in the list's search as you would, so the people found are the ones worth an email
  * no employees link on the page: the People tab itself, scrolled a few times (slowly)
  * each person card: the person's box around its profile link (whatever LinkedIn's class names are), the name
    (card title, else the photo's alt text, else the link's label), the headline ("Managing Director at Acme" ->
    title "Managing Director") and the profile link. "LinkedIn Member" cards (people outside your network, LinkedIn
    hides their name) are counted, not saved: a name is never guessed
  * the company page comes from social_profiles (found by the Google / Overture collect and the website source), or
    from the company's home page when none is known yet
  * stops the whole run (does not try to get round it) when LinkedIn shows a login wall, a security check or a
    "too many requests" page: sign in again in that window and start again
  * what each company's page showed is written to engine/state/linkedin_last.json (this PC only), to see why a
    card was not taken
Chrome keeps its own profile in engine/state/linkedin_chrome, so the login stays for the next runs. The waits between
companies and the companies per day are in engine/people_find.py (LINKEDIN_PAUSE / LINKEDIN_REST / LINKEDIN_DAY_MAX).
"""
import json
import os
import random
import re
import time
from urllib.parse import quote

import people_names as PN
from people_sources import Stop, name_similarity, person, result

KEY = "linkedin"
LABEL = "LinkedIn company page (your PC, your login)"
RUNS_ON = "pc"
COUNTRY = ""
NEEDS = []

PEOPLE_MAX = 60          # people read per company
SCROLLS = 5              # scrolls of the People tab (each loads ~10-12 more cards)
BIG = 50                 # LinkedIn members from which only the decision makers are searched
DM_QUERY = "owner OR founder OR director OR CEO OR manager OR head OR partner OR principal"
SEARCH_PAGES = (3, 2)    # pages of the employees list read: a small company, a big one (decision makers)
BLOCKED_URL = ("/login", "/authwall", "/checkpoint", "/uas/", "/challenge")
COMPANY_URL = re.compile(r"linkedin\.com/(company|school|showcase)/([^/?#\s]+)", re.I)
SKIP_TEXT = re.compile(r"^(connect|follow|message|view|pending|•|·|\d+(st|nd|rd|th)\+?|"
                       r"(1st|2nd|3rd)\+?( degree connection)?|linkedin member|status is .*|.*mutual connection.*|"
                       r"view .*profile|.*degree connection|.*followers?)$", re.I)
HIDDEN = re.compile(r"^linkedin member$", re.I)
NAME_OK = re.compile(r"^[A-Za-zÀ-ÿ'’.\- ]{3,60}$")
LAST_FILE = "linkedin_last.json"

# each person card of the People tab: the biggest box around a profile link that holds no other person's link (so it
# works whatever LinkedIn's class names are), with its title / subtitle when LinkedIn's classes are there, the photo's
# alt text, the link's label, and every line of the card's text (in order)
JS_CARDS = r"""
const prof = (h) => { const m = (h || '').match(/linkedin\.com\/in\/([^/?#]+)/i); return m ? m[1].toLowerCase() : ''; };
const ids = (el) => new Set([...el.querySelectorAll('a[href*="/in/"]')].map((x) => prof(x.href)).filter(Boolean));
// the texts a person sees, in order: not the screen-reader-only ones ("View Sam Porter’s profile") nor hidden ones
const seen_text = (box) => {
  const out = [], w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const t = n.textContent.replace(/\s+/g, ' ').trim();
    const el = n.parentElement;
    if (!t || !el || !el.getClientRects().length || out.includes(t)) continue;
    if (el.closest('.visually-hidden, .a11y-text, [class*="visually-hidden"]')) continue;
    out.push(t);
  }
  return out;
};
const out = [], seen = new Set();
const mains = [...document.querySelectorAll('main')].sort((x, y) => ids(y).size - ids(x).size);
const root = mains.length && ids(mains[0]).size ? mains[0] : document;
for (const a of root.querySelectorAll('a[href*="/in/"]')) {
  const id = prof(a.href);
  if (!id || seen.has(id) || !a.getClientRects().length || a.closest('header, nav, aside, footer, #global-nav')) continue;
  seen.add(id);
  let card = a;
  while (card.parentElement && card.parentElement !== document.body && ids(card.parentElement).size <= 1
         && (card.parentElement.innerText || '').length < 800) card = card.parentElement;
  const pick = (sel) => { const e = card.querySelector(sel); return e ? seen_text(e).join(' ') : ''; };
  const img = card.querySelector('img[alt]');
  out.push({url: 'https://www.linkedin.com/in/' + id,
            title: pick('.org-people-profile-card__profile-title, .artdeco-entity-lockup__title'),
            sub: pick('.artdeco-entity-lockup__subtitle, .org-people-profile-card__profile-info .lt-line-clamp'),
            alt: img ? img.alt.trim() : '', label: (a.getAttribute('aria-label') || '').trim(),
            texts: seen_text(card).slice(0, 15)});
}
return out;
"""

# what the page says about the company: its name, the people LinkedIn lists for it, its size
JS_FACTS = r"""
const t = document.body ? document.body.innerText : '';
const m = t.match(/(\d[\d,.]*\s*[KkMm]?\+?)\s+associated members?/);
const e = t.match(/(\d[\d,.]*\s*[KkMm]?\+?(?:\s*[-–]\s*\d[\d,.]*\s*[KkMm]?\+?)?)\s+employees/);
const h = document.querySelector('h1');
const s = document.querySelector('a[href*="/search/results/people/"][href*="currentCompany"]');
return {members: m ? m[1] : '', size: e ? e[1].replace(/\s+/g, '') + ' employees' : '', name: h ? h.innerText.trim() : '',
        search: s ? s.href : ''};
"""


# how far the page is: profile links shown (not the top bar's), "no results", and its first words (for linkedin_last.json)
JS_PAGE = r"""
const links = [...document.querySelectorAll('a[href*="/in/"]')]
  .filter((a) => a.getClientRects().length && !a.closest('header, nav, aside, footer, #global-nav'));
const box = document.querySelector('main') || document.body;
const text = ((box && box.innerText) || '').replace(/\s+/g, ' ');
return {links: links.length, mains: document.querySelectorAll('main').length, none: /no results found/i.test(text),
        text: text.slice(0, 300)};
"""


def wait_people(driver, seconds=15):
    """waits (reading the page, nothing more is asked of LinkedIn) until the page shows people or says it has none
    -> what the page shows (JS_PAGE)"""
    end = time.time() + seconds
    info = {}
    while True:
        info = driver.execute_script(JS_PAGE) or {}
        if info.get("links") or info.get("none") or time.time() > end:
            return info
        time.sleep(1.5)


def company_page(url):
    """any linkedin company link -> https://www.linkedin.com/company/<slug>/ ('' = not a company page)"""
    m = COMPANY_URL.search(url or "")
    if not m or m.group(2).lower() in ("company", "share"):
        return ""
    return f"https://www.linkedin.com/{m.group(1).lower()}/{m.group(2)}/"


def first_line(text):
    """the first line of a card text: 'Sam Porter\\n· 2nd' -> 'Sam Porter'"""
    return re.split(r"[\n·•]", text or "")[0].strip()


def clean_name(text):
    n = re.split(r"[,(|]", text or "")[0]                       # "Jane Smith, CPA" / "Jane Smith (She/Her)"
    n = re.sub(r"[^\w'’.\- À-ÿ]", " ", n)                       # emoji and symbols
    n = " ".join(n.split())
    return n if NAME_OK.match(n) and len(n.split()) >= 2 and n.lower() != "linkedin member" else ""


def label_name(text):
    """a photo's alt text or a link's label -> the name in it ('View Sam Porter’s profile' -> 'Sam Porter')"""
    t = re.sub(r"^(view|open|profile (photo|picture) of|photo of)\s+", "", (text or "").strip(), flags=re.I)
    return re.sub(r"[’']s?\s+(profile|photo|picture).*$|\s+(profile )?(photo|picture)$", "", t, flags=re.I).strip()


def is_name(text, strict=False):
    """a person's name (not a job, a heading or a company): the same check as every saved person. strict (a line of
    the card, not its name field): every word written with a capital ("Where they live" is not a name)"""
    n = clean_name(first_line(text))
    if strict and any(w[:1].islower() and w.lower() not in PN.PARTICLES for w in n.split()):
        return ""
    return n if n and PN.parse(n)["is_person"] else ""


def hidden(card):
    """a "LinkedIn Member" card: LinkedIn hides the name of people outside your network"""
    title = first_line(card.get("title", ""))
    texts = card.get("texts") or []
    return bool(HIDDEN.match(title) or (not title and texts and HIDDEN.match(first_line(texts[0]))))


def title_of(headline):
    """'Managing Director at Acme Pty Ltd | Growth' -> 'Managing Director'"""
    h = re.split(r"\s+(?:at|@)\s+|\s+[|•·]\s+", headline or "", maxsplit=1)[0]
    return " ".join(h.split())[:120]


def card_person(card, page_url):
    """one People-tab card -> person dict, or None (a hidden member, no name)"""
    if hidden(card):
        return None
    texts = [first_line(t) for t in card.get("texts", [])]
    texts = [t for t in texts if t.strip(" ·•") and not SKIP_TEXT.match(t.strip(" ·•"))]
    name = (is_name(card.get("title", "")) or is_name(label_name(card.get("alt", "")))
            or is_name(label_name(card.get("label", ""))) or next((is_name(t, True) for t in texts if is_name(t, True)), ""))
    if not name:
        return None
    headline = " ".join((card.get("sub") or "").split())
    if not headline:
        at = next((i for i, t in enumerate(texts) if clean_name(t) == name), -1)
        headline = next((t for t in texts[at + 1:] if clean_name(t) != name and len(t) > 2), "")
    return person(name, title_of(headline), confidence="medium", evidence_url=page_url,
                  linkedin_url=card.get("url", ""), role_text=f"LinkedIn: {headline}"[:300])


def members_of(text):
    """'1,234' -> 1234, '10K+' -> 10000, '' -> None"""
    m = re.match(r"^\s*([\d.,]+)\s*([KkMm]?)", text or "")
    if not m or not re.search(r"\d", m.group(1)):
        return None
    n = float(m.group(1).replace(",", ""))
    return int(n * {"k": 1_000, "m": 1_000_000}.get(m.group(2).lower(), 1))


def check_blocked(driver):
    url = (driver.current_url or "").lower()
    if any(b in url for b in BLOCKED_URL):
        raise Stop("LinkedIn shows a login / security check page: sign in again in that Chrome window, then "
                   "start the LinkedIn run again (nothing was tried to get round it)")
    try:                                         # what the page shows (not the texts hidden in its code)
        text = (driver.execute_script("return document.body ? document.body.innerText.slice(0, 200000) : ''") or "").lower()
    except Exception:  # noqa: BLE001 - then the page's source
        text = (driver.page_source or "")[:300_000].lower()
    if "too many requests" in text or "you've reached the weekly" in text:
        raise Stop("LinkedIn says too many requests: wait a few hours before the next LinkedIn run")
    if "commercial use limit" in text or "monthly limit for profile searches" in text:
        raise Stop("LinkedIn says the monthly limit of people searches is reached: the LinkedIn source waits until "
                   "LinkedIn resets it (next month)")


def search_url(link, keywords="", page=1):
    """the company's employees list (LinkedIn's people search behind "51-200 employees"), with words typed in its
    search and a page number"""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    u = urlsplit(link)
    q = [(k, v) for k, v in parse_qsl(u.query) if k not in ("keywords", "page")]
    if keywords:
        q.append(("keywords", keywords))
    if page > 1:
        q.append(("page", str(page)))
    return urlunsplit(("https", "www.linkedin.com", u.path, urlencode(q), ""))


def website_linkedin(company, ctx):
    """the company's LinkedIn link from its home page (one page read)"""
    from people_sources import website
    url = company.get("website_url") or ""
    if not url:
        return ""
    try:
        res = website.find({**company}, {**ctx, "fetcher": ctx.setdefault("fetcher", website.PE.Fetcher())})
        return res["company"].get("linkedin_url", "")
    except Exception:  # noqa: BLE001 - no link then
        return ""


def read_tab(driver, url, people, seen, stats, scrolls):
    """the person cards of the page now open (and after each scroll): named people into `people`. -> how many cards
    the page showed (also the ones read before)"""
    shown = 0
    for i in range(scrolls + 1):
        cards = driver.execute_script(JS_CARDS) or []
        shown = max(shown, len(cards))
        for card in cards:
            if card.get("url") in seen:
                continue
            seen.add(card.get("url"))
            p = card_person(card, url)
            if hidden(card):
                stats["hidden"] += 1
            elif p:
                people.setdefault(p["linkedin_url"], p)
            else:
                stats["no_name"] += 1
            if len(stats["cards"]) < 40:
                stats["cards"].append({k: card.get(k) for k in ("title", "sub", "alt", "label")}
                                      | {"texts": (card.get("texts") or [])[:8], "taken": (p or {}).get("name", "")})
        if len(people) >= PEOPLE_MAX or i == scrolls:
            return shown
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(random.uniform(3, 6))           # a person reading, not a script racing down the page
        check_blocked(driver)


def keep_last(company, page, facts, stats, people):
    """engine/state/linkedin_last.json: what the last companies' pages showed (this PC only)"""
    try:
        import common as C
        path = os.path.join(C.STATE_DIR, LAST_FILE)
        old = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        old = ([{"company": company.get("name"), "id": company.get("id"), "page": page, "facts": facts,
                 "hidden": stats["hidden"], "no_name": stats["no_name"], "taken": [p["name"] for p in people],
                 "pages": stats["pages"], "cards": stats["cards"]}] + old)[:10]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old, f, ensure_ascii=False, indent=1)
    except Exception:  # noqa: BLE001 - only a help to look at, never stops a run
        pass


def summary(people, stats, members, facts, company_name):
    """the 'what happened' line of one company"""
    parts = [f"{len(people)} people with a name"]
    if stats["hidden"]:
        parts.append(f"{stats['hidden']} hidden by LinkedIn (LinkedIn Member)")
    if stats["no_name"]:
        parts.append(f"{stats['no_name']} cards without a readable name")
    if members:
        parts.append(f"{members:,} on LinkedIn")
    if facts.get("size"):
        parts.append(facts["size"])
    if stats["listed"] is not None:
        parts.append(f"employees list{' (decision makers)' if stats['leaders_only'] else ''}: {stats['listed']}")
    name = (facts.get("name") or "").strip()
    if name and name_similarity(name, company_name) < 0.6:     # maybe a parent organisation
        parts.append(f"LinkedIn page: {name}")
    if not people and stats["hidden"]:
        parts.append("LinkedIn shows names only of people in your network")
    return " · ".join(parts)


def open_page(driver, url, stats, kind):
    """opens a page like a person would, waits until its people show, notes what it showed"""
    driver.get(url)
    time.sleep(random.uniform(3, 5))
    check_blocked(driver)
    info = wait_people(driver)
    stats["pages"].append({"kind": kind, "url": url, **info})
    return info


def employees_list(driver, link, keywords, pages, found, seen, stats):
    """the company's employees list (with words typed in its search), page by page -> (new people found in it, person
    cards it showed)"""
    before, cards = len(found), 0
    for n in range(1, pages + 1):
        time.sleep(random.uniform(4, 8))
        url = search_url(link, keywords, n)
        info = open_page(driver, url, stats, "employees list" + (" (decision makers)" if keywords else ""))
        if info.get("none"):
            break
        shown = read_tab(driver, url, found, seen, stats, 1)
        stats["pages"][-1]["cards"] = shown
        cards += shown
        if shown < 10 or len(found) >= PEOPLE_MAX:     # the last page
            break
    return len(found) - before, cards


def find(company, ctx):
    driver = ctx["driver"]
    page = next((company_page(u) for u in company.get("linkedin_urls") or [] if company_page(u)), "")
    update = {}
    if not page:
        page = company_page(website_linkedin(company, ctx))
        if page:
            update = {"linkedin_url": page, "linkedin_source_url": company.get("website_url", "")}
    if not page:
        return result(status="skipped", detail="no LinkedIn company page known (none on its website either)")
    people_url = page + "people/"
    stats = {"hidden": 0, "no_name": 0, "cards": [], "pages": [], "listed": None, "leaders_only": False}
    open_page(driver, people_url, stats, "people tab")
    facts = driver.execute_script(JS_FACTS) or {}
    members = members_of(facts.get("members", ""))
    big = (members if members is not None else members_of(facts.get("size", "")) or 0) >= BIG
    seen, found = set(), {}
    stats["pages"][-1]["cards"] = read_tab(driver, people_url, found, seen, stats, 0)    # the People tab's first screen
    link = facts.get("search", "")
    if link:
        # the employees list behind "51-200 employees": a big company's decision makers first; everyone when that
        # finds nobody (or for a small company)
        listed, cards = employees_list(driver, link, DM_QUERY, SEARCH_PAGES[1], found, seen, stats) if big else (0, 0)
        stats["leaders_only"] = cards > 0
        if not cards:
            listed, cards = employees_list(driver, link, "", SEARCH_PAGES[0], found, seen, stats)
        stats["listed"] = listed
    else:
        # no employees link: the People tab, scrolled (a big company: its own search box for the decision makers)
        url = people_url
        if big:
            time.sleep(random.uniform(3, 6))
            url = people_url + "?keywords=" + quote(DM_QUERY)
            open_page(driver, url, stats, "people tab (decision makers)")
        read_tab(driver, url, found, seen, stats, SCROLLS)
    rank = {s: i for i, s in enumerate(PN.SENIORITY)}
    people = sorted(found.values(), key=lambda p: rank.get(PN.seniority_of(p["title"]), 99))[:PEOPLE_MAX]
    keep_last(company, page, facts, stats, people)
    if members:
        update["linkedin_members"] = members
    if facts.get("size"):
        update["company_size"] = facts["size"]
    return result(people, detail=summary(people, stats, members, facts, company.get("name", "")), company=update)
