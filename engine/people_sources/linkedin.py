"""People source: the company's LinkedIn page, "People" tab, in YOUR Chrome with YOUR LinkedIn login (runs on the PC).

Updated version of your main.py:
  * opens <company page>/people/ (the employees list) instead of the company's About page, where names are not
    shown, and scrolls it a few times (slowly) to load more people
  * reads each person card: name, headline ("Managing Director at Acme" -> title "Managing Director") and the
    profile link; "LinkedIn Member" (hidden profiles) is skipped
  * the company page comes from social_profiles (found by the Google / Overture collect and the website source), or
    from the company's home page when none is known yet
  * stops the whole run (does not try to get round it) when LinkedIn shows a login wall, a security check or a
    "too many requests" page: sign in again in that window and start again
  * waits 5-10 s between companies (as your script did) and 2-4 s between scrolls
Chrome keeps its own profile in engine/state/linkedin_chrome, so the login stays for the next runs.
"""
import random
import re
import time

from people_sources import Stop, person, result

KEY = "linkedin"
LABEL = "LinkedIn company page (your PC, your login)"
RUNS_ON = "pc"
COUNTRY = ""
NEEDS = []

PEOPLE_MAX = 60          # people read per company
SCROLLS = 5              # scrolls of the People tab (each loads ~10-12 more cards)
BLOCKED_URL = ("/login", "/authwall", "/checkpoint", "/uas/", "/challenge")
COMPANY_URL = re.compile(r"linkedin\.com/(company|school|showcase)/([^/?#\s]+)", re.I)
SKIP_TEXT = re.compile(r"^(connect|follow|message|view|pending|•|·|\d+(st|nd|rd|th)\+?|"
                       r"(1st|2nd|3rd)\+?( degree connection)?|linkedin member|status is .*|.*mutual connection.*)$",
                       re.I)
NAME_OK = re.compile(r"^[A-Za-zÀ-ÿ'’.\- ]{3,60}$")

# reads the person cards of the People tab: profile link, the card's title / subtitle when LinkedIn's classes are
# there, and every text of the card (in order) as a fallback when they change
JS_CARDS = r"""
const out = [], seen = new Set();
for (const a of document.querySelectorAll('a[href*="/in/"]')) {
  const url = a.href.split('?')[0].replace(/\/$/, '');
  if (seen.has(url)) continue;
  const card = a.closest('li') || a.closest('section') || a.parentElement;
  if (!card) continue;
  seen.add(url);
  const texts = [];
  for (const el of card.querySelectorAll('*')) {
    if (el.children.length === 0) {
      const t = (el.innerText || el.textContent || '').trim();
      if (t && !texts.includes(t)) texts.push(t);
    }
  }
  const pick = (sel) => { const e = card.querySelector(sel); return e ? (e.innerText || '').trim() : ''; };
  out.push({url, texts: texts.slice(0, 15),
            title: pick('.org-people-profile-card__profile-title, .artdeco-entity-lockup__title'),
            sub: pick('.artdeco-entity-lockup__subtitle, .org-people-profile-card__profile-info .lt-line-clamp')});
}
return out;
"""


def company_page(url):
    """any linkedin company link -> https://www.linkedin.com/company/<slug>/ ('' = not a company page)"""
    m = COMPANY_URL.search(url or "")
    if not m or m.group(2).lower() in ("company", "share"):
        return ""
    return f"https://www.linkedin.com/{m.group(1).lower()}/{m.group(2)}/"


def clean_name(text):
    n = re.split(r"[,(|]", text or "")[0]                       # "Jane Smith, CPA" / "Jane Smith (She/Her)"
    n = re.sub(r"[^\w'’.\- À-ÿ]", " ", n)                       # emoji and symbols
    n = " ".join(n.split())
    return n if NAME_OK.match(n) and len(n.split()) >= 2 and n.lower() != "linkedin member" else ""


def title_of(headline):
    """'Managing Director at Acme Pty Ltd | Growth' -> 'Managing Director'"""
    h = re.split(r"\s+(?:at|@)\s+|\s+[|•·]\s+", headline or "", maxsplit=1)[0]
    return " ".join(h.split())[:120]


def card_person(card, page_url):
    """one People-tab card -> person dict, or None (hidden member, no name)"""
    texts = [t for t in card.get("texts", []) if t.strip(" ·•") and not SKIP_TEXT.match(t.strip(" ·•"))]
    name = clean_name(card.get("title", "")) or next((clean_name(t) for t in texts if clean_name(t)), "")
    if not name:
        return None
    headline = card.get("sub", "").strip()
    if not headline:
        after = texts[texts.index(next(t for t in texts if clean_name(t) == name)) + 1:] if any(
            clean_name(t) == name for t in texts) else texts
        headline = next((t for t in after if clean_name(t) != name and len(t) > 2), "")
    return person(name, title_of(headline), confidence="medium", evidence_url=page_url,
                  linkedin_url=card.get("url", ""), role_text=f"LinkedIn: {headline}"[:300])


def check_blocked(driver):
    url = (driver.current_url or "").lower()
    if any(b in url for b in BLOCKED_URL):
        raise Stop("LinkedIn shows a login / security check page: sign in again in that Chrome window, then "
                   "start the LinkedIn run again (nothing was tried to get round it)")
    src = (driver.page_source or "")[:300_000].lower()
    if "too many requests" in src or "you've reached the weekly" in src:
        raise Stop("LinkedIn says too many requests: wait a few hours before the next LinkedIn run")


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
    driver.get(people_url)
    time.sleep(random.uniform(3, 5))
    check_blocked(driver)
    seen = {}
    for i in range(SCROLLS + 1):
        for card in driver.execute_script(JS_CARDS) or []:
            p = card_person(card, people_url)
            if p and p["linkedin_url"] not in seen:
                seen[p["linkedin_url"]] = p
        if len(seen) >= PEOPLE_MAX or i == SCROLLS:
            break
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(random.uniform(2, 4))
        check_blocked(driver)
    people = list(seen.values())[:PEOPLE_MAX]
    return result(people, detail=f"{len(people)} people on the LinkedIn People tab", company=update)
