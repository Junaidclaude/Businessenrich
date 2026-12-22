# ============================================================
# ENGINE COPY of maps_scraper_full.py (made 2026-12-22 for Phase C). The original file is never edited.
# The engine (engine/google_area.py) imports ONLY the Google Maps part of this copy (Chrome: search, scroll the
# list, click each card, read the panel). Changes in this copy:
#   * OUTPUT_FILE / PROGRESS_FILE point to engine/state/ (business_urls.xlsx and progress.txt are never touched)
#   * FIND_EMAILS / EMAIL_BROWSER_FALLBACK = False: the old email crawler (rotating browser User-Agents, SSL checks
#     off, Chrome fallback) is NOT used. Websites are visited by the polite fetcher of scripts/pilot_enrich.py.
#   * Chrome no longer hides that it is automated (--disable-blink-features=AutomationControlled removed).
#   * collect_cards() takes the full search text (keyword + place + state + country) and the zoom.
#   * DEBUG_DUMP_PAGES = 0 (no debug files).
# ============================================================
# Google Maps business collector + email finder  (v2 - click-each-card)
#
# WHAT IS NEW IN THIS VERSION
#  1. Click-each-card: the results list stays open on the left. For every card
#     the script CLICKS it, waits for the right-hand panel, scrolls the panel,
#     opens the hours drop-down and the About tab, and reads everything.
#     No page reloads per business -> much faster than before.
#  2. FULL address: read from the panel (street, suburb, state, postcode,
#     country). The list card only shows a short address - that was the
#     reason your Excel had incomplete addresses. All line breaks are removed.
#     Suburb / state / postcode are also split into their own columns.
#  3. Saved ONE BY ONE: every business is appended to a live CSV the moment
#     it is scraped, and the Excel file is refreshed every few businesses.
#  4. Emails are searched in the BACKGROUND (plain requests, no Chrome) while
#     Chrome keeps scraping the next businesses. Nothing waits for emails.
#  5. Organisation type: Non-profit / Government / Private business /
#     Individual practitioner / Education, with confidence + evidence + ABN.
#     Uses the Google category, the business name, the website domain
#     (.gov.au, .org.au, .id.au ...) and the website text (ACNC, "registered
#     charity", "Pty Ltd", "Dr ...", etc.).
#
# Install once:  pip install selenium pandas openpyxl requests
# NOTE: Scraping Google Maps is against Google's Terms. It can be blocked or
# break when Google changes its page.
# ============================================================

import os
os.environ.setdefault("SE_AVOID_STATS", "true")   # stops the harmless 'Error sending stats to Plausible' message
import html as htmllib
import math
import os
import random
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, wait as futures_wait

import pandas as pd
import requests
from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# ---------------- SETTINGS (edit these) ----------------
KEYWORDS        = ["mental health"]                    # location comes from your file
INPUT_FILE      = r"D:\scrping\au_postcodes.csv"  # .csv or .xlsx. Needs: latitude, longitude (+ postcode, place_name, state_code)
OUTPUT_FILE     = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "maps_engine_unused.xlsx")   # engine copy: never business_urls.xlsx
PROGRESS_FILE   = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "maps_engine_progress.txt")      # remembers finished rows so you can stop and resume

STATES          = None        # e.g. ["ACT", "NSW"] (uses state_code column). None = all rows
START_ROW       = 0           # first data row to use (0 = first)
MAX_ROWS        = 1          # None = ALL rows (2 = quick test)

BATCH_MIN_ROWS  = 10          # after 10-12 searched locations ...
BATCH_MAX_ROWS  = 12
PAUSE_MINUTES   = 5           # ... rest this long. Start with 5; raise it if Google shows captchas. 0 = never rest (high block risk)

HEADLESS        = False       # False = you can SEE Chrome clicking the cards (best for the first test). True = hidden
ZOOM            = 12          # map zoom per search (bigger number = smaller area)
MAX_PER_SEARCH  = 500         # safety cap only. Scrolling normally ends when Google says 'end of the list'

# Country is taken from each row of your input file: a "country" column (e.g. Australia) and/or a
# "country_code" column (e.g. AU). These two are used ONLY when the file has neither column.
DEFAULT_COUNTRY      = "Australia"
DEFAULT_COUNTRY_CODE = "au"

# ---- click-each-card mode ----
CLICK_EACH_CARD = True        # True = click every card and read the right-hand panel (full details)
SCRAPE_ABOUT    = True        # also open the About tab (accessibility, amenities, offerings ...)
SCROLL_PANEL    = True        # scroll the right-hand panel so everything is rendered
BLOCK_IMAGES    = True        # do not load photos in Chrome (faster). If panels come back empty, set False
SCROLL_WAIT_MAX = 9.0         # list scrolling: max seconds to wait for NEW cards after each scroll (stops waiting as soon as they appear)

# ---- safety: Google block / captcha protection ----
BLOCK_PAUSE_MIN = 15          # if Google blocks (captcha / "unusual traffic" / 3 empty searches in a row / 5 failed panels in a row)
BLOCK_PAUSE_MAX = 30          # ... save, close Chrome, rest this many minutes (random), open a fresh Chrome and retry
MAX_BLOCK_RETRIES = 2         # after this many failed retries the script stops cleanly (everything is saved; run it again later)
DELAY_MIN       = 0.2         # small RANDOM wait between cards (seconds). Keep it random, never fixed
DELAY_MAX       = 0.8
SAVE_EXCEL_EVERY = 25         # Excel refreshed after this many businesses (the live CSV is written after EVERY business)

BACKFILL_DETAILS_ONLY = False # True = do not search; only fill details for businesses already saved that lack them
DETAIL_BATCH    = 40          # backfill mode: rest after this many pages ...
DETAIL_PAUSE_MINUTES = 5      # ... for this many minutes
DEBUG_DUMP_PAGES = 0          # saves raw panel text of the first N businesses to debug_page_N.txt (0 = off)

FIND_EMAILS     = False       # visit websites (requests, not Chrome) to find emails + organisation type
EMAIL_WORKERS   = 8           # websites checked in parallel (in the background)
EMAIL_SITE_TIMEOUT = 75      # max seconds spent on ONE website (dead / very slow sites can not block the other checks)
EMAIL_MAX_EXTRA_PAGES = 8     # after the homepage, check up to this many more pages (contact, about, team, privacy, sitemap ...)
EMAIL_BROWSER_FALLBACK = False# at the END, sites with no email / that would not open are re-checked in real Chrome (JS sites, bot-blocked sites)
EMAIL_BROWSER_MAX = None      # None = all such sites. A number = only that many per run (the browser pass is the slowest part)
RETRY_FAILED_SITES = True     # re-try sites that failed to open in an earlier run (and old 'not_found' rows from the old, shallow crawler)
EMAIL_ONLY = False            # True = do NOT search Google; only (re)check emails of businesses already in your file
# -------------------------------------------------------

COLUMNS = [
    "keyword", "business_name", "category",
    "org_type", "org_type_confidence", "org_type_evidence", "abn",
    "rating", "review_count", "price_level",
    "address", "country", "suburb", "biz_state", "biz_postcode", "phone", "website_url", "website_home_url",
    "email", "email_page_url", "other_emails", "email_status", "email_note",
    "hours", "about_all", "business_status", "plus_code",
    "listing_url", "found_from", "details_status",
    "search_postcode", "search_place", "state", "search_lat", "search_lng",
    "business_lat", "business_lng", "distance_km",
]
COL_WIDTH = {
    "keyword": 16, "business_name": 32, "category": 22, "org_type": 24, "org_type_confidence": 11,
    "org_type_evidence": 46, "abn": 15, "rating": 8, "review_count": 10, "price_level": 10,
    "address": 52, "country": 14, "suburb": 16, "biz_state": 8, "biz_postcode": 10, "phone": 16, "website_url": 36, "website_home_url": 32,
    "email_note": 32, "email": 30, "email_page_url": 34, "other_emails": 30, "email_status": 12, "hours": 48,
    "about_all": 60, "business_status": 16, "plus_code": 18, "listing_url": 30, "found_from": 10,
    "details_status": 12, "search_postcode": 10, "search_place": 18, "state": 7,
}
DAY_RE = re.compile(r"^(mon|tue|wed|thu|fri|sat|sun)", re.I)
GLYPH_RE = re.compile(r"[\ue000-\uf8ff]")          # Google's icon font characters
PRICE_RE = re.compile(r"[$\u20b9\u00a3\u20ac]{1,4}[\d,]*(?:\s?[\u2013\-+]\s?[$\u20b9\u00a3\u20ac]?[\d,]+)?")
ADDR_TAIL_RE = re.compile(r"(?:,\s*)?([^,]+?)\s+(NSW|VIC|QLD|SA|WA|TAS|NT|ACT)\s+(\d{4})\b", re.I)
ABN_RE = re.compile(r"\bABN\s*:?\s*((?:\d\s?){11})\b", re.I)

PHONE_RE = re.compile(
    r"(?<![\d])("
    r"\(0[2378]\)\s?\d{4}\s?\d{4}"
    r"|0[2378]\s?\d{4}\s?\d{4}"
    r"|04\d{2}\s?\d{3}\s?\d{3}"
    r"|1[38]00\s?\d{3}\s?\d{3}"
    r"|13\s?\d{2}\s?\d{2}"
    r"|\+61\s?\d(?:\s?\d{4}){2}"
    r"|\+61\s?4\d{2}\s?\d{3}\s?\d{3}"
    r")(?![\d])"
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
MAILTO_RE = re.compile(r"""href=["']mailto:([^"'?>\s]+)""", re.I)
CFEMAIL_RE = re.compile(r"""data-cfemail=["']([0-9a-fA-F]+)["']""")
LINK_RE = re.compile(r"""<a\s[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)
BAD_EMAIL_PARTS = ("sentry", "wixpress", "example.", "domain.com", "yourdomain", "your-email", "email@email",
                   "@2x", "u003e", "schema.org", "w3.org", "wordpress.", "gravatar", "cloudflare", "godaddy",
                   "yoursite", "mysite.com", "yourcompany", "@test.", "@email.com", "johndoe", "john.doe", "jane.doe")
LOCAL_BAD = {"name", "user", "username", "email", "yourname", "your.name", "test", "you", "someone", "example",
             "firstname", "lastname", "first.last", "name.surname", "youremail", "your", "mail"}
LOW_LOCALS = ("noreply", "no-reply", "donotreply", "do-not-reply", "mailer-daemon", "postmaster", "webmaster",
              "abuse", "privacy", "unsubscribe", "bounce")
SOCIAL_HOSTS = ("facebook.com", "fb.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "tiktok.com",
                "youtube.com", "pinterest.com", "wa.me", "whatsapp.com", "threads.net")
BLOCK_TAG_RE = re.compile(r"(?i)</?\s*(?:br|p|div|li|ul|ol|tr|td|th|table|h[1-6]|section|article|footer|header|address|"
                          r"form|button|label|option|nav|main|aside|blockquote|hr)\b[^>]*>")
BAD_EMAIL_END = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".woff", ".woff2")
PAGE_WORDS = ("contact", "about", "enquir", "get-in-touch", "getintouch", "reach-us", "find-us")
WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Accept-Language": "en-AU,en;q=0.9",
}

# ---------------- organisation type (non-profit / government / private / individual) ----------------
T_NONPROFIT = "Non-profit / charity"
T_GOV = "Government / public"
T_PRIVATE = "Private business"
T_INDIV = "Individual / sole practitioner"
T_EDU = "Education"
T_UNKNOWN = "Unknown"

# (regex, points, label) applied to the WEBSITE TEXT
TEXT_RULES = {
    T_NONPROFIT: [
        (r"\bacnc\b", 4, "mentions ACNC"),
        (r"registered charity|charity registration", 4, "registered charity"),
        (r"not[- ]for[- ]profit|non[- ]profit|nonprofit", 4, "not-for-profit wording"),
        (r"incorporated association|public benevolent institution|deductible gift recipient|\bdgr\b", 3, "association / DGR wording"),
        (r"\bdonate\b|\bdonation|fundrais", 1, "donation / fundraising"),
        (r"\bvolunteer", 1, "volunteers"),
        (r"our members|membership", 1, "membership"),
    ],
    T_GOV: [
        (r"\b(?:australian|commonwealth|state|nsw|queensland|victorian?|western australian?|south australian?|tasmanian?|act|northern territory) government\b", 4, "government wording"),
        (r"\bdepartment of (?:health|communities|human services|education)", 3, "government department"),
        (r"\b(?:city|shire|regional|municipal|local) council\b", 3, "council"),
        (r"local health district|hospital and health service|health service district|\bpublic hospital\b", 3, "public health service"),
        (r"crown copyright|\bcopyright (?:state|commonwealth) of", 3, "crown / state copyright"),
    ],
    T_PRIVATE: [
        (r"\bpty\.? ?ltd\b|\bpty\.? limited\b|proprietary limited", 4, "Pty Ltd"),
        (r"\bprivate (?:practice|hospital|clinic)\b", 3, "private practice / clinic"),
        (r"\bmedicare rebate|\bgap fee|\bbulk[- ]bill|\bour fees\b|\bbook (?:now|online|an appointment)\b", 1, "fees / bookings"),
        (r"\b(?:group|holdings|enterprises|clinics?) (?:pty|ltd|limited)\b", 2, "company wording"),
    ],
    T_INDIV: [
        (r"\bsole trader\b|\bsolo practi", 4, "sole trader / solo practitioner"),
        (r"\bi am a (?:registered |clinical |provisional |qualified )?(?:psychologist|counsel+or|therapist|social worker|psychotherapist|coach)", 3, "first-person practitioner bio"),
        (r"\bmy (?:practice|approach|clients)\b|\bi (?:work|offer|specialise|specialize|provide)\b", 1, "first-person wording"),
    ],
    T_EDU: [
        (r"\buniversity of\b|\btafe\b|\bhigh school\b|\bcollege\b", 2, "education wording"),
    ],
}
BUSINESS_WORDS = re.compile(
    r"\b(clinic|centre|center|group|services?|health|hub|practice|associates|psychology|psychologists|"
    r"counselling|counseling|institute|network|australia|pty|ltd|group|medical|wellbeing|wellness|"
    r"foundation|association|society|council|department)\b", re.I)
PRACTITIONER_CATS = ("psychologist", "psychiatrist", "counsel", "psychotherap", "therapist", "social worker",
                     "coach", "doctor", "general practitioner", "physician")
NONPROFIT_CATS = ("non-profit", "nonprofit", "charity", "association or organization", "community center",
                  "community centre", "foundation", "religious", "church", "social services organization",
                  "volunteer")
GOV_CATS = ("government", "public", "city hall", "council", "local government", "state government",
            "federal", "department", "public library", "public hospital")
EDU_CATS = ("university", "school", "college", "tafe", "educational")


def score_types(name, category, site, blob):
    """Return ({type: points}, {type: [reasons]}). Uses category, name, website domain and website text."""
    sc = {t: 0 for t in (T_NONPROFIT, T_GOV, T_PRIVATE, T_INDIV, T_EDU)}
    why = {t: [] for t in sc}

    def add(t, pts, reason):
        sc[t] += pts
        if reason not in why[t]:
            why[t].append(reason)

    cat = (category or "").lower()
    nm = (name or "").strip()
    host = urllib.parse.urlparse(site or "").netloc.lower().replace("www.", "")
    if any(k in cat for k in NONPROFIT_CATS):
        add(T_NONPROFIT, 4, f"Google category '{category}'")
    if any(k in cat for k in GOV_CATS):
        add(T_GOV, 4, f"Google category '{category}'")
    if any(k in cat for k in EDU_CATS):
        add(T_EDU, 3, f"Google category '{category}'")
    if host.endswith(".gov.au"):
        add(T_GOV, 5, "domain .gov.au")
    if host.endswith(".edu.au"):
        add(T_EDU, 5, "domain .edu.au")
    if host.endswith((".org.au", ".org", ".asn.au")):
        add(T_NONPROFIT, 2, f"domain {host.split('.', 1)[-1]}")
    if host.endswith(".id.au"):
        add(T_INDIV, 4, "domain .id.au (individuals)")
    if host.endswith((".com.au", ".net.au", ".com")):
        add(T_PRIVATE, 1, "commercial domain")
    if re.match(r"^(dr|prof|professor|mr|ms|mrs|miss)\.?\s", nm, re.I):
        add(T_INDIV, 3, "name starts with a personal title")
    if any(k in cat for k in PRACTITIONER_CATS):
        words = [w for w in re.split(r"\s+", nm) if w]
        looks_person = 2 <= len(words) <= 3 and all(re.fullmatch(r"[A-Z][a-zA-Z'\-]+", w) for w in words) \
            and not BUSINESS_WORDS.search(nm)
        if looks_person:
            add(T_INDIV, 3 if len(words) == 2 else 2, "name looks like a person + practitioner category")
        add(T_PRIVATE, 1, "practitioner category")
    if re.search(r"\b(pty\.? ?ltd|pty\.? limited|limited|ltd)\b", nm, re.I):
        add(T_PRIVATE, 3, "company suffix in name")
    if re.search(r"\b(inc|incorporated|foundation|association|society|charity)\b", nm, re.I):
        add(T_NONPROFIT, 2, "association / foundation wording in name")
    if re.search(r"\b(council|department of)\b", nm, re.I):
        add(T_GOV, 3, "council / department in name")
    if blob:
        for t, rules in TEXT_RULES.items():
            for pat, pts, label in rules:
                if re.search(pat, blob):
                    add(t, pts, label)
        if ABN_RE.search(blob) and not (sc[T_NONPROFIT] >= 4 or sc[T_GOV] >= 4):
            add(T_PRIVATE, 1, "ABN shown")
    return sc, why


def classify_org(name, category, site, blob=""):
    """Return (org_type, confidence, evidence)."""
    sc, why = score_types(name, category, site, (blob or "")[:60000].lower())
    ranked = sorted(sc.items(), key=lambda kv: kv[1], reverse=True)
    top, pts = ranked[0]
    second = ranked[1][1]
    if pts < 2 or (top == T_PRIVATE and pts < 2):
        return T_UNKNOWN, "low", "no clear signals"
    if top == T_PRIVATE and pts <= 2 and second == 0:
        return T_PRIVATE, "low", "; ".join(why[T_PRIVATE][:3]) + " (assumed: no non-profit / government signals)"
    margin = pts - second
    conf = "high" if (pts >= 5 and margin >= 2) else ("medium" if pts >= 3 and margin >= 1 else "low")
    return top, conf, "; ".join(why[top][:3])


def has_org_signal(blob):
    sc, _ = score_types("", "", "", (blob or "")[:60000].lower())
    return max(sc.values()) >= 3


_card_dump = 0
_dump_count = 0


def log(msg):
    print(f"{time.strftime('%H:%M:%S')}  {msg}", flush=True)


# ---------------- small helpers ----------------
def haversine_km(lat1, lng1, lat2, lng2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def home_url(url):
    if not url:
        return ""
    p = urllib.parse.urlparse(url.strip())
    if not p.netloc:
        return ""
    return f"{p.scheme or 'https'}://{p.netloc}".lower()


def flat(s):
    """Remove icon glyphs, line breaks, tabs and double spaces -> one clean line."""
    return re.sub(r"\s+", " ", GLYPH_RE.sub("", str(s or ""))).strip()


def phone_from_text(text):
    m = PHONE_RE.search(text or "")
    return m.group(1).strip() if m else ""


def clean_phone(text):
    if not text:
        return ""
    return re.sub(r"^\s*phone:?\s*", "", flat(text), flags=re.I).strip()


def listing_coords(href):
    m = re.search(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)", href)
    return (float(m.group(1)), float(m.group(2))) if m else None


def parse_address(addr):
    """'Deakin Health Hub, 2.2/63 Denison St, Deakin ACT 2600, Australia' -> (suburb, state, postcode)."""
    m = None
    for m in ADDR_TAIL_RE.finditer(addr or ""):
        pass
    if not m:
        return "", "", ""
    return m.group(1).strip(), m.group(2).upper(), m.group(3)


CODE2NAME = {
    "au": "Australia", "nz": "New Zealand", "in": "India", "us": "United States", "gb": "United Kingdom",
    "uk": "United Kingdom", "ca": "Canada", "ie": "Ireland", "sg": "Singapore", "za": "South Africa",
    "ae": "United Arab Emirates", "my": "Malaysia", "ph": "Philippines", "pk": "Pakistan", "bd": "Bangladesh",
    "lk": "Sri Lanka", "np": "Nepal", "de": "Germany", "fr": "France", "es": "Spain", "it": "Italy",
    "nl": "Netherlands", "se": "Sweden", "no": "Norway", "dk": "Denmark", "fi": "Finland", "ch": "Switzerland",
    "at": "Austria", "be": "Belgium", "pt": "Portugal", "pl": "Poland", "br": "Brazil", "mx": "Mexico",
    "ar": "Argentina", "cl": "Chile", "co": "Colombia", "jp": "Japan", "kr": "South Korea", "id": "Indonesia",
    "th": "Thailand", "vn": "Vietnam", "hk": "Hong Kong", "sa": "Saudi Arabia", "ng": "Nigeria",
    "ke": "Kenya", "eg": "Egypt", "tr": "Turkey",
}
NAME2CODE = {v.lower(): k for k, v in CODE2NAME.items() if k != "uk"}
# other spellings Google uses as the LAST part of an address
COUNTRY_ALIASES = {"usa", "us", "u.s.a.", "uk", "u.k.", "england", "scotland", "wales", "northern ireland",
                   "uae", "türkiye", "turkiye", "korea", "south korea"}
ALL_COUNTRY_WORDS = {v.lower() for v in CODE2NAME.values()} | COUNTRY_ALIASES
AU_TAIL_RE = re.compile(r"\b(NSW|VIC|QLD|SA|WA|TAS|NT|ACT)\s+\d{4}\s*$")

CUR = {"country": "", "cc": "au"}      # country of the location row being searched right now


def _s(v):
    return "" if v is None or (isinstance(v, float) and math.isnan(v)) or str(v).lower() == "nan" else str(v).strip()


def country_of_row(row):
    """(country name, 2-letter code) for one row of the input file."""
    name, code = _s(row.get("country")), _s(row.get("country_code")).lower()
    if not name and not code:
        return DEFAULT_COUNTRY, DEFAULT_COUNTRY_CODE
    if not name:
        name = CODE2NAME.get(code, "")
    if not code:
        code = NAME2CODE.get(name.lower(), DEFAULT_COUNTRY_CODE if not name else "")
    return name, code


def ensure_country(addr, country=None):
    """Add the country at the end of a COMPLETE address when it is missing.
    Never adds a second country; never touches short/partial addresses.
    If the country is unknown (old rows) only Australian 'STATE 1234' addresses are fixed."""
    addr = flat(addr)
    if not addr:
        return addr
    last = addr.rsplit(",", 1)[-1].strip().lower().rstrip(".")
    if last in ALL_COUNTRY_WORDS:
        return addr
    country = flat(country)
    if country:
        looks_complete = len(addr.split(",")) >= 3 or re.search(r"\d{4,6}", addr)
        return f"{addr}, {country}" if looks_complete else addr
    return f"{addr}, Australia" if AU_TAIL_RE.search(addr) else addr


def best_address(aria, visible):
    """Take the most complete of the two address readings (the visible text usually includes the country)."""
    a = re.sub(r"^Address:\s*", "", flat(aria), flags=re.I).strip()
    v = re.sub(r"^Address:\s*", "", flat(visible), flags=re.I).strip()
    return v if len(v) >= len(a) else a


def norm_name(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# ---------------- email finder + website text ----------------
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
]
AT_RE = re.compile(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", re.I)          # info [at] site (dot) com
DOT_RE = re.compile(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", re.I)
JSCONCAT_RE = re.compile(r"""['"]([A-Za-z0-9._%+\-]+)['"]\s*\+\s*['"]@['"]\s*\+\s*['"]([A-Za-z0-9.\-]+\.[A-Za-z]{2,})['"]""")
DATA_EMAIL_RE = re.compile(r"""data-(?:email|mail)=["']([^"']+)["']""", re.I)
SKIP_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".zip", ".doc", ".docx", ".xls", ".xlsx",
            ".mp4", ".mp3", ".css", ".js")
# (priority, words) - lower priority number = visited first
PAGE_PRIORITY = [
    (0, ("contact",)),
    (1, ("enquir", "inquir", "get-in-touch", "getintouch", "reach-us", "reach-out", "find-us", "book",
         "appointment", "referral", "location", "visit-us", "connect")),
    (2, ("about", "team", "staff", "people", "practitioner", "clinician", "our-", "who-we", "meet")),
    (3, ("privacy", "terms", "complaint", "feedback", "disclaimer", "legal", "support", "help")),
]
DEFAULT_PATHS = ("/contact", "/contact-us", "/contactus", "/about", "/about-us", "/get-in-touch",
                 "/enquiry", "/enquire", "/team", "/our-team", "/privacy-policy", "/privacy")
GENERIC_PREFIXES = ("info", "contact", "hello", "enquiries", "enquiry", "admin", "reception", "office",
                    "mail", "bookings", "booking", "appointments", "team", "general", "support", "clinic")


def decode_cfemail(hexstr):
    try:
        key = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i:i + 2], 16) ^ key) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


def find_emails(html, site_url=""):
    """Every way an email can be hidden in a page: mailto links, plain text, [at]/(dot) text, HTML entities,
    unicode escapes, Cloudflare-protected emails, JS string joins, data-email attributes, JSON-LD."""
    h = html or ""
    h = h.replace("\\u0040", "@").replace("\\x40", "@").replace("%40", "@")
    h = htmllib.unescape(h)
    h = DOT_RE.sub(".", AT_RE.sub("@", h))
    raw = []
    for m in MAILTO_RE.findall(h):
        raw += re.split(r"[,;]", urllib.parse.unquote(m))
    raw += [decode_cfemail(x) for x in CFEMAIL_RE.findall(h)]
    raw += [a + "@" + b for a, b in JSCONCAT_RE.findall(h)]
    raw += DATA_EMAIL_RE.findall(h)
    plain = [x.lower() for x in EMAIL_RE.findall(h)]
    raw += plain
    # emails split by inline tags, e.g. info<span>@</span>site.com.au  (block tags like <br>/<p> count as spaces)
    smart = re.sub(r"<[^>]+>", "", BLOCK_TAG_RE.sub(" ", h))
    for x in EMAIL_RE.findall(smart):
        xl = x.lower()
        if xl not in plain and not any(xl.endswith(pl) or pl.endswith(xl) for pl in plain):
            raw.append(x)
    out = []
    for e in raw:
        e = e.strip().strip(".").lower()
        if not EMAIL_RE.fullmatch(e) or len(e.split("@")[0]) > 64:
            continue
        if e.split("@")[0] in LOCAL_BAD:
            continue
        if e.endswith(BAD_EMAIL_END) or any(b in e for b in BAD_EMAIL_PARTS):
            continue
        if e not in out:
            out.append(e)
    return out


extract_emails = find_emails          # old name kept


def rank_emails(emails, site_url):
    """Same-website emails first, then general mailboxes (info@, contact@ ...); noreply / privacy / webmaster last."""
    host = urllib.parse.urlparse(site_url).netloc.lower().replace("www.", "")

    def key(ie):
        i, e = ie
        local, dom = e.split("@", 1)
        low = any(local.startswith(x) for x in LOW_LOCALS)
        same = host.endswith(dom) or dom.endswith(host)
        generic = local.split(".")[0] in GENERIC_PREFIXES
        return (1 if low else 0, 0 if same else 1, 0 if generic else 1, i)
    return [e for _, e in sorted(enumerate(emails), key=key)]


def html_to_text(html):
    html = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html or "")
    html = re.sub(r"(?is)<!--.*?-->", " ", html)
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def url_variants(home):
    """Ways to try to open a site: as given, with/without www, https and http."""
    p = urllib.parse.urlparse(home)
    host = p.netloc
    alt = host[4:] if host.startswith("www.") else "www." + host
    out = []
    for scheme in (p.scheme or "https", "https", "http"):
        for h in (host, alt):
            u = f"{scheme}://{h}"
            if u not in out:
                out.append(u)
    return out[:5]


DNS_WORDS = ("name or service not known", "getaddrinfo", "nameresolution", "nodename nor servname",
             "name resolution", "no address associated", "temporary failure in name")


def fetch_html(session, url, retries=2, deadline=None):
    """Open one page. Returns (html, final_url, ok, reason). Retries timeouts, switches browser identity on bot
    blocks (403/429/503), falls back to no-SSL-check on a broken certificate, gives up at once when the domain
    does not exist, and never goes past the deadline."""
    reason, verify, ua, conn_err = "unknown", True, 0, 0
    for _ in range(retries + 1):
        if deadline and time.time() > deadline:
            return "", url, False, "time limit for this website reached"
        try:
            session.headers["User-Agent"] = USER_AGENTS[ua % len(USER_AGENTS)]
            r = session.get(url, timeout=(6, 15), allow_redirects=True, verify=verify)
            if r.status_code in (403, 406, 429, 503) and ua < len(USER_AGENTS) - 1:
                reason, ua = f"http {r.status_code}", ua + 1
                time.sleep(0.6)
                continue
            if r.status_code >= 400:
                return "", r.url, False, f"http {r.status_code}"
            ct = r.headers.get("Content-Type", "").lower()
            if ct and "html" not in ct and "xml" not in ct:
                return "", r.url, False, "not a web page"
            enc = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
            return r.content[:1_500_000].decode(enc, errors="replace"), r.url, True, ""
        except requests.exceptions.SSLError:
            reason, verify = "ssl certificate error", False
        except requests.exceptions.Timeout:
            reason = "timeout"
            time.sleep(0.5)
        except requests.exceptions.ConnectionError as e:
            if any(w in str(e).lower() for w in DNS_WORDS):
                return "", url, False, "dns: domain not found"
            reason, conn_err = "connection refused / reset", conn_err + 1
            if conn_err >= 2:
                break
            time.sleep(0.5)
        except requests.RequestException as e:
            reason = type(e).__name__
            break
    return "", url, False, reason


def same_host(a, b):
    ha = urllib.parse.urlparse(a).netloc.lower().replace("www.", "")
    hb = urllib.parse.urlparse(b).netloc.lower().replace("www.", "")
    return ha == hb


def page_score(url_or_path, text=""):
    t = (urllib.parse.urlparse(url_or_path).path + " " + text).lower()
    for pr, words in PAGE_PRIORITY:
        if any(w in t for w in words):
            return pr
    return 9


def candidate_pages(html, base_url):
    """Links on the page that are likely to show an email, best first (contact, enquiry, about/team, privacy ...)."""
    found = []
    for href, inner in LINK_RE.findall(html or ""):
        text = re.sub(r"<[^>]+>", " ", inner).lower()
        h = href.strip()
        if h.lower().startswith(("mailto:", "tel:", "javascript:", "#", "sms:")):
            continue
        full = urllib.parse.urldefrag(urllib.parse.urljoin(base_url, h))[0]
        p = urllib.parse.urlparse(full)
        if p.scheme not in ("http", "https") or not same_host(full, base_url) or p.path.lower().endswith(SKIP_EXT):
            continue
        sc = page_score(full, text)
        if sc < 9 and full not in [u for _, u in found]:
            found.append((sc, full))
    found.sort(key=lambda x: x[0])
    return [u for _, u in found][:30]


def sitemap_pages(session, base_url):
    """Look in sitemap.xml for contact / about / team style pages."""
    root = urllib.parse.urljoin(base_url, "/sitemap.xml")
    xml, _, ok, _ = fetch_html(session, root, retries=0)
    if not ok:
        return []
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
    subs = [u for u in locs if u.lower().endswith(".xml")][:3]
    for sm in subs:
        x2, _, ok2, _ = fetch_html(session, sm, retries=0)
        if ok2:
            locs += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", x2)
    pages = [u for u in dict.fromkeys(locs) if not u.lower().endswith(".xml") and same_host(u, base_url)
             and not u.lower().endswith(SKIP_EXT) and page_score(u) < 9]
    pages.sort(key=page_score)
    return pages[:8]


def clean_site_url(url):
    """Website link from Google -> scheme://host/path (query and #fragment removed). Keeps branch pages."""
    if not url:
        return ""
    p = urllib.parse.urlparse(url.strip())
    if not p.netloc:
        return ""
    return f"{p.scheme or 'https'}://{p.netloc.lower()}{p.path.rstrip('/')}"


def site_key(r):
    return r.get("website_url") or r.get("website_home_url") or ""


def shrink_blob(texts, cap=20000):
    """Keep the start and the end (footer: ABN, Pty Ltd, charity number) of each page text - saves memory."""
    return " ".join(t if len(t) <= 7500 else t[:5000] + " " + t[-2500:] for t in texts)[:cap]


def crawl_site(site_url):
    """Background job (plain requests). Looks for an email everywhere a website can hide one:
    home page first, the exact page Google listed (branch / clinic page), then contact / enquiry / about / team /
    privacy pages, then sitemap.xml, then common URLs. Dead or slow sites stop at EMAIL_SITE_TIMEOUT seconds.
    Returns dict: email, page, other, status, blob (website text), abn, note."""
    res = {"email": "", "page": "", "other": "", "status": "site_error", "blob": "", "abn": "", "note": ""}
    t_end = time.time() + EMAIL_SITE_TIMEOUT
    home = home_url(site_url)
    host = urllib.parse.urlparse(home).netloc.lower().replace("www.", "")
    if any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS):
        res.update(status="social_page", note="website is a social-media page (no email can be read) [v3]")
        return res
    s = requests.Session()
    s.headers.update(WEB_HEADERS)
    html = final = reason = ""
    opened, dns_fails, first_reason = False, 0, ""
    for v in url_variants(home):                     # https / http, with / without www
        if time.time() > t_end:
            reason = reason or "time limit for this website reached"
            break
        html, final, ok, reason = fetch_html(s, v, deadline=t_end)
        if ok:
            opened = True
            break
        first_reason = first_reason or reason
        if reason.startswith("dns"):
            dns_fails += 1
            if dns_fails >= 2:                       # neither www nor non-www exists
                break
    if not opened:
        res["note"] = f"site did not open ({first_reason or reason}) [v3]"
        return res

    found, primary = {}, []                          # email -> page where it was found; emails of the listed page

    def add(emails, page):
        for e in emails:
            found.setdefault(e, page)

    add(find_emails(html, final), final)
    texts = [html_to_text(html)]
    visited = {final.rstrip("/")}
    queue = candidate_pages(html, final)
    checked = 1
    path = urllib.parse.urlparse(site_url).path
    if path.strip("/"):                              # Google listed a specific page (branch / clinic) -> check it
        spec = urllib.parse.urljoin(final, path)
        if spec.rstrip("/") not in visited:
            h, fu, ok2, _ = fetch_html(s, spec, retries=1, deadline=t_end)
            if ok2:
                visited.add(spec.rstrip("/"))
                visited.add(fu.rstrip("/"))
                checked += 1
                texts.append(html_to_text(h))
                es = find_emails(h, fu)
                add(es, fu)
                primary += es
                queue = candidate_pages(h, fu)[:5] + queue
    stage, fetched = 0, 0
    while fetched < EMAIL_MAX_EXTRA_PAGES and time.time() < t_end:
        need_email = not found
        need_type = not has_org_signal(" ".join(texts).lower())
        if not (need_email or need_type):
            break
        if not queue:
            if stage == 0 and need_email:
                queue, stage = sitemap_pages(s, final), 1
            elif stage <= 1 and need_email:
                queue, stage = [urllib.parse.urljoin(final, pth) for pth in DEFAULT_PATHS], 2
            else:
                break
            continue
        u = queue.pop(0)
        if u.rstrip("/") in visited:
            continue
        if not need_email and "about" not in u.lower():   # only an About page helps to decide the organisation type
            continue
        visited.add(u.rstrip("/"))
        h, fu, ok2, _ = fetch_html(s, u, retries=1, deadline=t_end)
        fetched += 1
        if not ok2:
            continue
        visited.add(fu.rstrip("/"))
        checked += 1
        texts.append(html_to_text(h))
        add(find_emails(h, fu), fu)

    full = " ".join(texts)[:60000]
    m = ABN_RE.search(full)
    first = rank_emails([e for e in found if e in primary], final)
    ranked = first + [e for e in rank_emails(list(found), final) if e not in first]
    res.update(email=ranked[0] if ranked else "", page=found[ranked[0]] if ranked else "",
               other="; ".join(ranked[1:4]), status="found" if ranked else "not_found", blob=shrink_blob(texts),
               abn=re.sub(r"\s", "", m.group(1)) if m else "",
               note=f"checked {checked} page(s)" + (" (stopped: time limit)" if time.time() >= t_end else "") + " [v3]")
    return res


# background e-mail machinery: starts as soon as a website is known, Chrome never waits for it
EMAIL_POOL = None
EMAIL_JOBS = {}      # website -> Future
EMAIL_DONE = {}      # website -> result dict (kept in memory only)


def email_pool():
    global EMAIL_POOL
    if EMAIL_POOL is None:
        EMAIL_POOL = ThreadPoolExecutor(max_workers=EMAIL_WORKERS)
    return EMAIL_POOL


def queue_email(r):
    site = site_key(r)
    if FIND_EMAILS and site and r.get("email_status") in ("", None) and site not in EMAIL_JOBS:
        EMAIL_JOBS[site] = email_pool().submit(crawl_site, site)


def prequeue_site(site):
    """Start the e-mail search the moment a website is SEEN on a card - before Chrome even clicks the card."""
    if FIND_EMAILS and site and site not in EMAIL_JOBS:
        EMAIL_JOBS[site] = email_pool().submit(crawl_site, site)


def set_org(r, blob=""):
    r["org_type"], r["org_type_confidence"], r["org_type_evidence"] = classify_org(
        r.get("business_name", ""), r.get("category", ""), r.get("website_home_url", ""), blob)


def collect_email_results(rows, wait=False):
    """Copy finished background results into the rows (email, org type, ABN)."""
    if wait and EMAIL_JOBS:
        pend = [f for f in EMAIL_JOBS.values() if not f.done()]
        if pend:
            log(f"  waiting for {len(pend)} website checks to finish...")
            futures_wait(pend)
    for r in rows:
        site = site_key(r)
        if not site or r.get("email_status") not in ("", None):
            continue
        job = EMAIL_JOBS.get(site)
        if job is None or not job.done():
            continue
        try:
            d = job.result()
        except Exception:
            d = {"email": "", "page": "", "other": "", "status": "site_error", "blob": "", "abn": "", "note": "crawler error"}
        r["email"], r["email_page_url"], r["other_emails"], r["email_status"] = d["email"], d["page"], d["other"], d["status"]
        r["email_note"] = d.get("note", "")
        if d.get("abn"):
            r["abn"] = d["abn"]
        set_org(r, d.get("blob", ""))


def browser_email_pass(driver, rows):
    """LAST RESORT, runs at the end: open sites that gave no email / would not open in REAL Chrome.
    Works for sites built with JavaScript (Wix, Squarespace ...) and sites that block plain requests."""
    todo = [r for r in rows if r.get("website_home_url") and r.get("email_status") in ("not_found", "site_error")
            and "browser" not in str(r.get("email_note", ""))]
    if EMAIL_BROWSER_MAX:
        todo = todo[:EMAIL_BROWSER_MAX]
    if not todo:
        return
    log(f"Browser pass: re-checking {len(todo)} websites in real Chrome (no email / did not open before)")
    try:
        driver.set_page_load_timeout(25)
    except Exception:
        pass
    for i, r in enumerate(todo, start=1):
        site = site_key(r)
        found, parts, opened, reason = {}, [], False, ""
        queue, visited = [site], set()
        while queue and len(visited) < 4 and not found:
            u = queue.pop(0)
            if u.rstrip("/") in visited:
                continue
            visited.add(u.rstrip("/"))
            try:
                driver.get(u)
            except TimeoutException:
                pass                                          # use whatever has loaded
            except Exception as e:
                reason = type(e).__name__
                continue
            time.sleep(random.uniform(1.5, 2.5))
            try:
                html, final = driver.page_source or "", driver.current_url
            except Exception:
                continue
            if final.startswith("chrome-error") or len(html) < 300:
                reason = "browser could not open it"
                continue
            opened = True
            for e in find_emails(html, final):
                found.setdefault(e, final)
            parts.append(html_to_text(html))
            if len(visited) == 1 and not found:
                queue += candidate_pages(html, final)[:3]
        ranked = rank_emails(list(found), site)
        if ranked:
            r["email"], r["email_page_url"], r["other_emails"] = ranked[0], found[ranked[0]], "; ".join(ranked[1:4])
            r["email_status"], r["email_note"] = "found", "found via browser"
        else:
            r["email_status"] = "not_found" if opened else "site_error"
            r["email_note"] = "browser checked: " + ("no email on site" if opened else (reason or "site did not open"))
        if parts:
            m = ABN_RE.search(" ".join(parts)[:60000])
            if m and not r.get("abn"):
                r["abn"] = re.sub(r"\s", "", m.group(1))
            set_org(r, shrink_blob(parts))
        if i % 10 == 0:
            save(rows)
            log(f"  browser pass: {i}/{len(todo)} | emails found so far in this pass: "
                f"{sum(1 for x in todo[:i] if x.get('email_note') == 'found via browser')}")
    save(rows)


# ---------------- Google Maps part ----------------
class BlockedError(Exception):
    """Google seems to be blocking us (captcha, unusual traffic, repeated empty results)."""


EMPTY_STREAK = 0


def is_blocked(driver):
    try:
        if "/sorry/" in driver.current_url.lower():
            return True
        txt = driver.execute_script("return (document.body && document.body.innerText || '').slice(0, 3000).toLowerCase()")
        if any(k in txt for k in ("unusual traffic", "not a robot", "captcha", "automated queries")):
            return True
        if driver.find_elements(By.CSS_SELECTOR, 'iframe[src*="recaptcha"]'):
            return True
    except Exception:
        pass
    return False


def make_driver():
    opts = webdriver.ChromeOptions()
    opts.add_argument("--window-size=1500,1000")          # wide window = list on the left, details panel on the right
    opts.add_argument("--lang=en-US")
    prefs = {"intl.accept_languages": "en-US,en"}
    if BLOCK_IMAGES:
        prefs["profile.managed_default_content_settings.images"] = 2
    opts.add_experimental_option("prefs", prefs)
    if HEADLESS:
        opts.add_argument("--headless=new")
    return webdriver.Chrome(options=opts)


def accept_consent(driver):
    try:
        btns = driver.find_elements(By.XPATH, "//button[.//span[contains(., 'Accept all')]]")
        if btns:
            btns[0].click()
            time.sleep(2)
    except Exception:
        pass


# finds the RIGHT-HAND business panel (not the results list, which is also a role=main block)
PANEL_HELPER_JS = r"""
function getPanel() {
  const mains = Array.from(document.querySelectorAll('div[role="main"]')).filter(m => !m.querySelector('div[role="feed"]'));
  const withH1 = mains.filter(m => m.querySelector('h1'));
  return withH1[withH1.length - 1] || mains[mains.length - 1] || null;
}
"""

CARD_JS = r"""
const feed = document.querySelector('div[role="feed"]');
if (!feed) return [];
const out = [];
feed.querySelectorAll('div[role="article"]').forEach(card => {
  const p = card.querySelector('a[href*="/maps/place/"]');
  if (!p) return;
  const w = card.querySelector('a[data-value="Website"]');
  const rt = card.querySelector('[role="img"][aria-label*="star"]');
  const lines = [];
  const tw = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = tw.nextNode())) {
    const t = (n.nodeValue || '').replace(/\s+/g, ' ').trim();
    if (!t) continue;
    if (n.parentElement && n.parentElement.closest('a, button')) continue;
    lines.push(t);
  }
  out.push({
    href: p.href,
    name: p.getAttribute('aria-label') || '',
    website: w ? w.href : '',
    rating_label: rt ? (rt.getAttribute('aria-label') || '') : '',
    lines: lines,
    text: card.innerText || ''
  });
});
return out;
"""

CLICK_CARD_JS = r"""
const key = arguments[0];
const feed = document.querySelector('div[role="feed"]');
if (!feed) return false;
const a = Array.from(feed.querySelectorAll('a[href*="/maps/place/"]')).find(x => x.href.split('?')[0] === key);
if (!a) return false;
a.scrollIntoView({block: 'center'});
a.click();
return true;
"""

READY_JS = PANEL_HELPER_JS + r"""
const p = getPanel();
if (!p) return {h1: '', label: '', addr: false};
const h = p.querySelector('h1');
return {h1: h ? h.innerText : '', label: p.getAttribute('aria-label') || '', addr: !!p.querySelector('button[data-item-id="address"]')};
"""

SCROLL_JS = PANEL_HELPER_JS + r"""
const P = getPanel();
if (!P) return 0;
let best = null, gap = 0;
[P].concat(Array.from(P.querySelectorAll('div'))).forEach(d => {
  const g = d.scrollHeight - d.clientHeight;
  if (g > gap && d.clientHeight > 200) { gap = g; best = d; }
});
if (best) { best.scrollTop = arguments[0] === 'up' ? 0 : best.scrollTop + best.clientHeight * 0.9; }
return gap;
"""

CLICK_HOURS_JS = PANEL_HELPER_JS + r"""
const P = getPanel();
if (!P) return false;
const el = P.querySelector('[data-item-id="oh"]') || P.querySelector('[aria-label*="Show open hours"]') ||
           P.querySelector('[aria-label*="open hours"]') || P.querySelector('div[jsaction*="openhours"]');
if (!el) return false;
el.click();
return true;
"""

DETAIL_JS = PANEL_HELPER_JS + r"""
const clean = s => (s || '').replace(/[\ue000-\uf8ff]/g, '').replace(/\s+/g, ' ').trim();
const P = getPanel() || document;
const q = s => P.querySelector(s);
const at = (el, a) => el ? (el.getAttribute(a) || '') : '';
const out = {};
const cat = q('button[jsaction*="category"]');
out.category = cat ? clean(cat.innerText) : '';
out.rating_label = at(q('[role="img"][aria-label*="star"]'), 'aria-label');
const rv = q('span[aria-label$=" reviews"], span[aria-label$=" review"]');
out.reviews_label = rv ? at(rv, 'aria-label') : '';
out.price = at(q('span[aria-label^="Price"]'), 'aria-label');
out.address = at(q('button[data-item-id="address"]'), 'aria-label');
const ab = q('button[data-item-id="address"]');
const abt = ab ? (ab.querySelector('.Io6YTe, .fontBodyMedium') || ab) : null;
out.address_text = abt ? clean(abt.innerText) : '';
out.phone = at(q('button[data-item-id^="phone"]'), 'aria-label');
out.website = at(q('a[data-item-id="authority"]'), 'href');
out.plus_code = at(q('button[data-item-id="oloc"]'), 'aria-label');
const rows = [];
P.querySelectorAll('table tr').forEach(tr => {
  const cells = Array.from(tr.querySelectorAll('td')).map(td => clean(td.innerText)).filter(Boolean);
  if (cells.length > 1) rows.push(cells[0] + ': ' + cells.slice(1).join(' '));
});
out.hours_rows = rows;
out.page_text = P.innerText || '';
return out;
"""

ABOUT_JS = PANEL_HELPER_JS + r"""
const clean = s => (s || '').replace(/[\ue000-\uf8ff]/g, '').replace(/\s+/g, ' ').trim();
const panel = getPanel();
if (!panel) return {sections: [], raw: ''};
const sections = [];
panel.querySelectorAll('h2').forEach(h => {
  const box = h.parentElement;
  const items = Array.from(box.querySelectorAll('li'))
    .map(li => clean(li.getAttribute('aria-label') || li.innerText)).filter(Boolean);
  if (items.length) sections.push([clean(h.innerText), items]);
});
return {sections: sections, raw: clean(panel.innerText)};
"""


END_JS = r"""
const f = document.querySelector('div[role="feed"]');
if (!f) return false;
return /you.ve reached the end of the list/i.test(f.innerText || '');
"""
COUNT_JS = "return document.querySelectorAll('div[role=\"feed\"] div[role=\"article\"]').length"


FEED_POS_JS = r"""
const f = document.querySelector('div[role="feed"]');
if (!f) return null;
const r = f.getBoundingClientRect();
return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + Math.min(r.height / 2, 400))};
"""
FEED_SCROLL_JS = r"""
const f = document.querySelector('div[role="feed"]');
if (!f) return false;
const a = f.querySelectorAll('div[role="article"]');
if (a.length) { a[a.length - 1].scrollIntoView({block: 'end'}); }
f.scrollTop = f.scrollHeight;
return true;
"""


def scroll_feed(driver, nudge=False):
    """Scroll the results list the way a person does: real mouse-wheel (Chrome DevTools), plus scrollIntoView on the
    last card and scrollTop as backups. Looks the list up fresh each time (no stale element errors)."""
    try:
        pos = driver.execute_script(FEED_POS_JS)
        if pos:
            if nudge:                                     # small scroll up, then down: re-triggers Google's loader
                driver.execute_cdp_cmd("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": pos["x"], "y": pos["y"], "deltaX": 0, "deltaY": -400})
                time.sleep(0.3)
            driver.execute_cdp_cmd("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": pos["x"], "y": pos["y"], "deltaX": 0, "deltaY": 2500})
    except Exception:
        pass
    try:
        driver.execute_script(FEED_SCROLL_JS)
    except Exception:
        pass


def collect_cards(driver, keyword, lat, lng, query=None, zoom=None):
    """Load the search, scroll the results list to the end; return {clean_listing_url: card_dict}.
    Scrolling stops as soon as Google says 'You've reached the end of the list' and never waits longer than needed."""
    global EMPTY_STREAK, _card_dump
    q = urllib.parse.quote_plus(query or keyword)          # engine: "keyword in Place STATE postcode, Country"
    driver.get(f"https://www.google.com/maps/search/{q}/@{lat},{lng},{zoom or ZOOM}z?hl=en&gl={CUR['cc'] or 'au'}")
    accept_consent(driver)
    if is_blocked(driver):
        raise BlockedError("Google captcha / unusual-traffic page")
    try:
        feed = WebDriverWait(driver, 15).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'div[role="feed"]'))
        )
    except TimeoutException:
        if is_blocked(driver):
            raise BlockedError("Google captcha / unusual-traffic page")
        try:
            txt = driver.execute_script("return (document.body && document.body.innerText || '').toLowerCase()")
        except Exception:
            txt = ""
        if "can't find" in txt or "no results" in txt:
            log("  Google says: no results for this area")
            return {}
        EMPTY_STREAK += 1
        log(f"  no results list ({EMPTY_STREAK} in a row) - single result, slow page, or block")
        if EMPTY_STREAK >= 3:
            raise BlockedError("3 searches in a row returned no list")
        return {}

    found, stale, why = {}, 0, "reached MAX_PER_SEARCH"
    while len(found) < MAX_PER_SEARCH:
        for c in driver.execute_script(CARD_JS):
            key = c["href"].split("?")[0]
            if key and key not in found:
                c["full_href"] = c["href"]
                found[key] = c
                if DEBUG_DUMP_PAGES and _card_dump < 3:
                    _card_dump += 1
                    try:
                        with open(os.path.join(os.path.dirname(OUTPUT_FILE) or ".", "debug_cards.txt"), "a", encoding="utf-8") as f:
                            f.write(f"--- {c['name']} ---\nlines: {c.get('lines')}\nrating_label: {c.get('rating_label')}\n\n")
                    except Exception:
                        pass
        try:
            at_end = driver.execute_script(END_JS)
            n_before = driver.execute_script(COUNT_JS)
        except Exception:
            at_end, n_before = False, len(found)
        if at_end:
            why = "end of the list reached"
            break
        scroll_feed(driver)
        grew, t0, nudged = False, time.time(), False
        while time.time() - t0 < SCROLL_WAIT_MAX:         # wait only until new cards appear
            time.sleep(random.uniform(0.3, 0.6))
            try:
                if driver.execute_script(COUNT_JS) > n_before:
                    grew = True
                    break
                if driver.execute_script(END_JS):
                    break
            except Exception:
                pass                                      # a temporary page error must NOT end the scrolling
            if not nudged and time.time() - t0 > 3.5:     # nothing loaded yet: scroll up a little and down again
                scroll_feed(driver, nudge=True)
                nudged = True
        if grew:
            stale = 0
            log(f"  list loading more... {driver.execute_script(COUNT_JS)} listings so far")
            time.sleep(random.uniform(0.2, 0.7))          # irregular, human-like pause
        else:
            try:
                if driver.execute_script(END_JS):
                    why = "end of the list reached"
                    break
            except Exception:
                pass
            stale += 1
            if stale >= 3:
                why = "no more listings loaded after 3 tries"
                break
    log(f"  list scrolling finished: {len(found)} listings ({why})")
    if found:
        EMPTY_STREAK = 0
    try:
        driver.execute_script("arguments[0].scrollTop = 0", feed)
    except Exception:
        pass
    return found


def strip_glyphs(s):
    return GLYPH_RE.sub("", s or "")


def to_float(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return ""


def to_count(s):
    s = str(s or "").replace(",", "").strip().upper()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(K?)", s)
    if not m:
        return ""
    return int(round(float(m.group(1)) * (1000 if m.group(2) else 1)))


def parse_rating(label, text=""):
    m = re.search(r"(\d(?:\.\d)?)\s*stars?\s*([\d,.]+K?)?", label or "", re.I)
    if m:
        return to_float(m.group(1)), to_count(m.group(2)) if m.group(2) else ""
    flat_t = re.sub(r"\s+", " ", text or "")
    m = re.search(r"(?<![\d.])(\d\.\d)\s*\(([\d,.]+K?)\)", flat_t)
    if m:
        return to_float(m.group(1)), to_count(m.group(2))
    return "", ""


HOURS_START_RE = re.compile(r"^(Open|Opens|Closed|Closes|Temporarily|Permanently)\b", re.I)


def is_phone_text(t):
    t = t.strip(" ·⋅")
    return bool(t) and bool(re.fullmatch(r"[+\d()\s\-.]+", t)) and len(re.sub(r"\D", "", t)) >= 8


def clean_name(name):
    return re.sub(r"\s*·?\s*Visited link\s*$", "", name or "").strip()


def parse_card(card):
    """Quick data from the list card (fallback only - the side panel has the full, correct values)."""
    out = {"rating": "", "review_count": "", "price_level": "", "category": "", "address": "", "phone": ""}
    lines = [re.sub(r"\s+", " ", strip_glyphs(x)).strip() for x in (card.get("lines") or [])]
    lines = [x for x in lines if x]
    if not lines:
        lines = [re.sub(r"\s+", " ", strip_glyphs(x)).strip() for x in (card.get("text", "") or "").split("\n")]
        lines = [x for x in lines if x]
    nm = clean_name(card.get("name", ""))
    out["rating"], out["review_count"] = parse_rating(card.get("rating_label", ""), " ".join(lines))

    start = 0
    for i, x in enumerate(lines):
        if re.fullmatch(r"\(\s*[\d,.]+K?\s*\)", x):
            start = i + 1
            if not out["review_count"]:
                out["review_count"] = to_count(x.strip("() "))
            break
    else:
        for i, x in enumerate(lines):
            if nm and x == nm:
                start = i + 1
        if start < len(lines) and lines[start].lower() == "no reviews":
            start += 1

    block, rest = [], []
    for i in range(start, len(lines)):
        x = lines[i]
        if HOURS_START_RE.match(x) or is_phone_text(x) or x[:1] in "\"“":
            rest = lines[i:]
            break
        block.append(x)
    prices = [x for x in block if PRICE_RE.fullmatch(x)]
    block = [x for x in block if x not in prices]
    segs, cur = [], []
    for x in block:
        if re.fullmatch(r"[·⋅]+", x):
            segs.append(" ".join(cur).strip()); cur = []
        else:
            cur.append(x.strip(" ·⋅"))
    segs.append(" ".join(cur).strip())
    segs = [x for x in segs if x]
    prices += [x for x in segs if PRICE_RE.fullmatch(x)]
    if prices:
        out["price_level"] = prices[0]
    segs = [x for x in segs if x not in prices and not is_phone_text(x)]
    if segs:
        out["category"] = segs[0]
        if len(segs) > 1:
            out["address"] = segs[-1]
    for x in rest:
        if is_phone_text(x):
            out["phone"] = x.strip(" ·⋅")
            break
        m = PHONE_RE.search(x)
        if m and not out["phone"] and not HOURS_START_RE.match(x):
            out["phone"] = m.group(1)
    return out


# ---------------- reading the right-hand panel ----------------
def wait_panel(driver, expected_name, prev_url, timeout=10):
    """Wait until the panel shows THIS business (not the previous one). Returns True when ready."""
    want = norm_name(expected_name)
    t0 = time.time()
    name_ok_at = None
    while time.time() - t0 < timeout:
        try:
            st = driver.execute_script(READY_JS)
        except Exception:
            st = {}
        got = norm_name(st.get("h1", "")) or norm_name(st.get("label", ""))
        url_changed = prev_url is None or driver.current_url != prev_url or (time.time() - t0) > 4
        if got and want and (got == want or want in got or got in want) and url_changed:
            if st.get("addr"):
                return True
            name_ok_at = name_ok_at or time.time()
            if time.time() - name_ok_at > 1.5:          # some businesses have no address (service-area businesses)
                return True
        time.sleep(0.2)
    return False


def read_panel(driver, expected_name, prev_url=None):
    """Read everything from the business panel that is currently open."""
    global _dump_count
    res = {"status": "failed", "category": "", "rating": "", "review_count": "", "price_level": "",
           "address": "", "phone": "", "website": "", "plus_code": "", "hours": "", "about_all": "",
           "business_status": ""}
    if not wait_panel(driver, expected_name, prev_url):
        return res
    if SCROLL_PANEL:
        try:
            for _ in range(3):
                driver.execute_script(SCROLL_JS, "down")
                time.sleep(0.2)
            driver.execute_script(SCROLL_JS, "up")
        except Exception:
            pass
    try:
        d = driver.execute_script(DETAIL_JS)
    except Exception:
        return res

    res["category"] = d.get("category", "")
    res["rating"], res["review_count"] = parse_rating(d.get("rating_label", ""), d.get("page_text", ""))
    if d.get("reviews_label"):
        m = re.search(r"([\d,.]+K?)\s*reviews?", d["reviews_label"], re.I)
        if m:
            res["review_count"] = to_count(m.group(1)) or res["review_count"]
    res["price_level"] = re.sub(r"^Price:\s*", "", flat(d.get("price", "")), flags=re.I)
    res["address"] = best_address(d.get("address", ""), d.get("address_text", ""))     # FULL address incl. country, one line
    res["phone"] = clean_phone(re.sub(r"^Phone:\s*", "", flat(d.get("phone", "")), flags=re.I))
    res["website"] = d.get("website", "")
    res["plus_code"] = re.sub(r"^Plus code:\s*", "", flat(d.get("plus_code", "")), flags=re.I).strip()
    head = flat(d.get("page_text", ""))[:900]
    m = re.search(r"\b(Permanently closed|Temporarily closed)\b", head, re.I)
    res["business_status"] = m.group(1).capitalize() if m else ""

    hours = d.get("hours_rows", [])
    if not any(DAY_RE.match(h) for h in hours):         # hours are folded: click the arrow, wait for the table
        try:
            if driver.execute_script(CLICK_HOURS_JS):
                for _ in range(6):
                    time.sleep(0.2)
                    hours = driver.execute_script(DETAIL_JS).get("hours_rows", [])
                    if any(DAY_RE.match(h) for h in hours):
                        break
        except Exception:
            pass
    seen_h = []
    for h in hours:
        h = flat(h)
        if DAY_RE.match(h) and h not in seen_h:
            seen_h.append(h)
    order = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    seen_h.sort(key=lambda h: order.index(h[:3].lower()))
    res["hours"] = " | ".join(seen_h)

    if SCRAPE_ABOUT:
        try:
            tabs = driver.find_elements(By.XPATH, "//button[@role='tab'][starts-with(@aria-label,'About')]")
            if tabs:
                driver.execute_script("arguments[0].click()", tabs[0])
                a = {"sections": [], "raw": ""}
                for _ in range(8):                      # wait up to ~2 s for the About content
                    time.sleep(0.25)
                    a = driver.execute_script(ABOUT_JS)
                    if a.get("sections"):
                        break
                lines = []
                for head_t, items in a.get("sections", []):
                    if items:
                        lines.append(f"{head_t}: " + "; ".join(dict.fromkeys(items)))
                res["about_all"] = "\n".join(lines) or a.get("raw", "")
        except Exception:
            pass

    if DEBUG_DUMP_PAGES and _dump_count < DEBUG_DUMP_PAGES:
        _dump_count += 1
        try:
            p = os.path.join(os.path.dirname(OUTPUT_FILE) or ".", f"debug_page_{_dump_count}.txt")
            with open(p, "w", encoding="utf-8") as f:
                f.write(f"NAME: {expected_name}\nURL: {driver.current_url}\n\n--- raw panel text ---\n{d.get('page_text', '')}\n\n--- about ---\n{res['about_all']}\n")
        except Exception:
            pass

    res["status"] = "ok" if (res["category"] and res["address"]) else "partial"
    return res


def open_by_click(driver, listing_key, name):
    """Click the card in the results list and read the panel. Returns (details, list_still_open)."""
    prev = driver.current_url
    try:
        clicked = driver.execute_script(CLICK_CARD_JS, listing_key)
    except Exception:
        clicked = False
    if clicked:
        d = read_panel(driver, name, prev_url=prev)
        if d["status"] != "failed":
            return d, True
    # fallback: open this one business page directly (the list is lost afterwards)
    d = open_page_details(driver, listing_key, name)
    return d, False


def open_page_details(driver, listing_url, name=""):
    """Open ONE business page by URL (used by backfill mode and as fallback)."""
    driver.get(listing_url + ("&" if "?" in listing_url else "?") + f"hl=en&gl={CUR['cc'] or 'au'}")
    try:
        WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.CSS_SELECTOR, "h1")))
    except TimeoutException:
        return {"status": "failed", "category": "", "rating": "", "review_count": "", "price_level": "",
                "address": "", "phone": "", "website": "", "plus_code": "", "hours": "", "about_all": "",
                "business_status": ""}
    if not name:
        try:
            name = driver.execute_script(READY_JS).get("h1", "")
        except Exception:
            name = ""
    return read_panel(driver, name or "x", prev_url=None)


def apply_details(r, d):
    """Copy panel details into the row. Panel values win over card values when not empty."""
    for k in ("category", "rating", "review_count", "price_level", "address", "plus_code", "hours",
              "about_all", "business_status"):
        if d.get(k) not in ("", None):
            r[k] = d[k]
    if d.get("phone") and not r.get("phone"):
        r["phone"] = d["phone"]
    site = home_url(d.get("website", ""))
    if site and not r.get("website_url"):
        r["website_url"] = clean_site_url(d.get("website", ""))
    if site and not r.get("website_home_url"):
        r["website_home_url"] = site
        if r.get("email_status") == "no_website":
            r["email_status"] = ""
    if d.get("address"):
        r["address"] = ensure_country(r["address"], r.get("country"))
    r["suburb"], r["biz_state"], r["biz_postcode"] = parse_address(r.get("address", ""))
    r["details_status"] = d["status"]
    if d["status"] in ("ok", "partial"):
        r["found_from"] = "panel"


# ---------------- run control ----------------
def select_rows(df):
    if STATES and "state_code" in df.columns:
        df = df[df["state_code"].astype(str).str.upper().isin([s.upper() for s in STATES])]
    df = df.iloc[START_ROW:]
    if MAX_ROWS:
        df = df.head(MAX_ROWS)
    return df


def load_progress():
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, encoding="utf-8") as f:
            return set(line.strip() for line in f if line.strip())
    return set()


def mark_done(key):
    with open(PROGRESS_FILE, "a", encoding="utf-8") as f:
        f.write(key + "\n")


def live_csv_path():
    return os.path.splitext(OUTPUT_FILE)[0] + "_live.csv"


def append_live(row):
    """Write ONE business to the live CSV right away (crash-safe, instant)."""
    p = live_csv_path()
    try:
        new_file = not os.path.exists(p) or os.path.getsize(p) == 0
        pd.DataFrame([row], columns=COLUMNS).to_csv(p, mode="a", header=new_file, index=False, encoding="utf-8-sig")
    except PermissionError:
        log("!! live CSV is open in another program - close it (data stays in memory).")


def write_excel(df):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="Businesses")
        ws = xw.sheets["Businesses"]
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = ws.dimensions
        head_fill = PatternFill("solid", fgColor="1F4E78")
        for i, col in enumerate(df.columns, start=1):
            c = ws.cell(row=1, column=i)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = head_fill
            c.alignment = Alignment(vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(i)].width = COL_WIDTH.get(col, 14)
        wrap = Alignment(vertical="top", wrap_text=True)
        for col in ("hours", "about_all", "address", "org_type_evidence"):
            if col in df.columns:
                idx = list(df.columns).index(col) + 1
                for r in range(2, len(df) + 2):
                    ws.cell(row=r, column=idx).alignment = wrap


def save(rows):
    """Full save: live CSV (always) + Excel. If Excel is open, the CSV still has everything."""
    df = pd.DataFrame(rows, columns=COLUMNS)
    for c in ("hours", "about_all"):
        df[c] = df[c].map(lambda v: v[:32000] if isinstance(v, str) else v)
    try:
        df.to_csv(live_csv_path(), index=False, encoding="utf-8-sig")
    except PermissionError:
        log("!! live CSV is open in another program - close it.")
    try:
        write_excel(df)
    except PermissionError:
        log("!! Excel file is open. CLOSE it - your data is safe in the live CSV meanwhile.")


def load_saved():
    """Load earlier results: newest of Excel / live CSV."""
    cp, xl = live_csv_path(), os.path.exists(OUTPUT_FILE)
    cs = os.path.exists(cp)
    df = None
    str_cols = {"search_postcode": str, "biz_postcode": str}
    if cs and (not xl or os.path.getmtime(cp) >= os.path.getmtime(OUTPUT_FILE)):
        log("Loading earlier results from the live CSV")
        df = pd.read_csv(cp, dtype=str_cols)
    elif xl:
        df = pd.read_excel(OUTPUT_FILE, dtype=str_cols)
    if df is None:
        return None
    df = df.fillna("")
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = ""
    return df[COLUMNS]


def pause(seconds):
    end = time.time() + seconds
    while True:
        left = end - time.time()
        if left <= 0:
            break
        log(f"  resting... {int(left // 60)} min {int(left % 60)} s left")
        time.sleep(min(60, left))


PLACE_ID_RE = re.compile(r"!1s(0x[0-9a-f]+:0x[0-9a-f]+)", re.I)


def unique_keys(href, name, coords):
    """Keys that identify ONE business. Two listings are the same business if ANY key matches:
    1) Google's permanent place id (in the URL), 2) name + rounded coordinates, 3) the clean URL."""
    keys = set()
    m = PLACE_ID_RE.search(href or "")
    if m:
        keys.add("id:" + m.group(1).lower())
    if href:
        keys.add("url:" + href.split("?")[0])
    nm = norm_name(clean_name(name))
    if nm and coords:
        keys.add(f"nc:{nm}|{round(coords[0], 4)}|{round(coords[1], 4)}")
    return keys


def row_keys(r):
    coords = None
    try:
        if r.get("business_lat") not in ("", None) and r.get("business_lng") not in ("", None):
            coords = (float(r["business_lat"]), float(r["business_lng"]))
    except (ValueError, TypeError):
        pass
    return unique_keys(str(r.get("listing_url", "")), str(r.get("business_name", "")), coords)


def cool_down(driver, rows, reason):
    """Save everything, close Chrome, rest 15-30 min, open a fresh Chrome."""
    global EMPTY_STREAK
    collect_email_results(rows)
    save(rows)
    mins = random.randint(BLOCK_PAUSE_MIN, BLOCK_PAUSE_MAX)
    log(f"!! POSSIBLE GOOGLE BLOCK: {reason}. Data saved. Resting {mins} min, then retrying with a fresh Chrome...")
    try:
        driver.quit()
    except BaseException:
        pass
    pause(mins * 60)
    EMPTY_STREAK = 0
    return make_driver()


def build_row(kw, listing, c, coords, dist, lat, lng, postcode, place, state):
    website = home_url(c["website"])
    info = parse_card(c)
    return {
        "keyword": kw, "business_name": clean_name(c["name"]),
        "category": info["category"], "rating": info["rating"],
        "review_count": info["review_count"], "price_level": info["price_level"],
        "address": info["address"], "country": CUR["country"], "suburb": "", "biz_state": "", "biz_postcode": "",
        "website_url": clean_site_url(c["website"]), "website_home_url": website, "phone": info["phone"] or phone_from_text(c["text"]),
        "email": "", "email_page_url": "", "other_emails": "",
        "email_status": "" if website else "no_website", "abn": "",
        "org_type": "", "org_type_confidence": "", "org_type_evidence": "",
        "hours": "", "about_all": "", "business_status": "", "plus_code": "",
        "listing_url": listing, "found_from": "list", "details_status": "card",
        "search_postcode": postcode, "search_place": place, "state": state,
        "search_lat": lat, "search_lng": lng,
        "business_lat": coords[0] if coords else "", "business_lng": coords[1] if coords else "",
        "distance_km": dist,
    }


def backfill_details(rows):
    pending = [r for r in rows if r.get("listing_url") and r.get("details_status") not in ("ok", "partial")]
    log(f"{len(pending)} businesses still need full details (pages are opened one by one)")
    if not pending:
        return True
    driver = make_driver()
    finished, done_n, batch = False, 0, 0
    try:
        for r in pending:
            CUR["country"] = r.get("country", "")
            CUR["cc"] = NAME2CODE.get(str(r.get("country", "")).lower(), DEFAULT_COUNTRY_CODE)
            apply_details(r, open_page_details(driver, r["listing_url"], r.get("business_name", "")))
            set_org(r)
            queue_email(r)
            done_n += 1
            batch += 1
            time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))
            if done_n % SAVE_EXCEL_EVERY == 0:
                collect_email_results(rows)
                save(rows)
                log(f"  details done: {done_n}/{len(pending)}")
            if batch >= DETAIL_BATCH and done_n < len(pending):
                save(rows)
                log(f"  {batch} pages done -> rest for Google")
                pause(DETAIL_PAUSE_MINUTES * 60)
                batch = 0
        finished = True
    except KeyboardInterrupt:
        log("Stopped by you (Ctrl+C). Saving...")
    finally:
        collect_email_results(rows)
        save(rows)
        try:
            driver.quit()
        except BaseException:
            pass
    return finished


def main():
    if INPUT_FILE.lower().endswith(".csv"):
        df = pd.read_csv(INPUT_FILE, dtype={"postcode": str})
    else:
        df = pd.read_excel(INPUT_FILE, dtype={"postcode": str})
    df.columns = [c.strip().lower() for c in df.columns]
    if "orig_row" in df.columns:
        df.index = df["orig_row"].astype(int)
    df = select_rows(df)

    rows, seen = [], set()
    old = load_saved()
    if old is not None:
        rows = old.to_dict("records")
        for r in rows:
            seen |= row_keys(r)
        log(f"{len(rows)} businesses already in your file - these will NOT be clicked again")
        for r in rows:                                   # old rows: add the missing country to saved addresses
            r["address"] = ensure_country(r.get("address", ""), r.get("country"))
            if not r.get("country") and r["address"].endswith(", Australia"):
                r["country"] = "Australia"
        retry = 0
        for r in rows:                                   # sites that failed / were checked only shallowly -> check again
            st, note = r.get("email_status"), str(r.get("email_note", ""))
            if not r.get("website_home_url") or not FIND_EMAILS:
                continue
            if (RETRY_FAILED_SITES and st == "site_error" and "browser" not in note) or \
               (st in ("not_found", "site_error") and not note) or \
               (st in ("not_found", "site_error") and "[v3]" not in note and "browser" not in note):
                r["email_status"], r["email_note"] = "", ""
                retry += 1
        if retry:
            log(f"{retry} websites will be re-checked for emails with the improved finder")
        for r in rows:                                   # old rows without organisation type / unfinished emails
            if not r.get("org_type"):
                set_org(r)
            queue_email(r)
        save(rows)                                       # one-time rewrite so Excel and live CSV have all columns

    if EMAIL_ONLY:
        if not rows:
            log("Nothing saved yet - run the normal search first.")
            return
        log("EMAIL_ONLY mode: no Google search, only emails / organisation type of saved businesses")
        driver = None
        try:
            collect_email_results(rows, wait=True)
            save(rows)
            if EMAIL_BROWSER_FALLBACK:
                driver = make_driver()
                browser_email_pass(driver, rows)
        except KeyboardInterrupt:
            log("Stopped by you (Ctrl+C). Saving...")
        finally:
            collect_email_results(rows)
            save(rows)
            if driver:
                try:
                    driver.quit()
                except BaseException:
                    pass
        log(f"Done. {sum(1 for r in rows if r.get('email'))} of {len(rows)} businesses have an email -> {OUTPUT_FILE}")
        return

    if BACKFILL_DETAILS_ONLY:
        if not rows:
            log("Nothing saved yet - run the normal search first.")
            return
        ok = backfill_details(rows)
        collect_email_results(rows, wait=True)
        save(rows)
        log("Details finished." if ok else "Stopped. Run again to continue the details.")
        return

    done = load_progress()
    todo = []
    for kw in KEYWORDS:
        for idx, row in df.iterrows():
            if f"{kw}|{idx}" not in done and not pd.isna(row.get("latitude")) and not pd.isna(row.get("longitude")):
                todo.append((kw, idx, row))
    log(f"{len(todo)} location rows to do (keywords: {KEYWORDS}). Chrome hidden: {HEADLESS}")
    log(f"Click every card and read the side panel: {'YES' if CLICK_EACH_CARD else 'NO - only list-card data (no hours/About, short address)'}")

    batch_count = 0
    batch_target = random.randint(BATCH_MIN_ROWS, BATCH_MAX_ROWS)
    driver = make_driver()
    finished = False
    since_excel = 0
    try:
        for n, (kw, idx, row) in enumerate(todo):
            key = f"{kw}|{idx}"
            lat, lng = float(row["latitude"]), float(row["longitude"])

            CUR["country"], CUR["cc"] = country_of_row(row)
            postcode = str(row.get("postcode", "")).replace(".0", "").zfill(4)
            place = str(row.get("place_name", ""))
            state = str(row.get("state_code", ""))
            log(f"[{kw}] row {idx} ({n + 1}/{len(todo)}): {place} {state} {postcode} ({lat}, {lng})")

            cards, attempt = {}, 0
            while True:
                try:
                    cards = collect_cards(driver, kw, lat, lng)
                    break
                except BlockedError as e:
                    attempt += 1
                    if attempt > MAX_BLOCK_RETRIES:
                        raise
                    driver = cool_down(driver, rows, str(e))
            new, already = [], 0
            for listing, c in cards.items():
                coords = listing_coords(c["full_href"])
                keys = unique_keys(c["full_href"], c["name"], coords)
                if keys & seen:                          # already in the Excel / already scraped in this run
                    already += 1
                    continue
                dist = round(haversine_km(lat, lng, *coords), 2) if coords else ""
                seen |= keys
                new.append((listing, c, coords, dist))
            log(f"  {len(cards)} listings: {len(new)} NEW (will be clicked), {already} already in your data (skipped)")
            for _l, _c, _co, _d in new:                  # e-mail search starts NOW for every website seen on the cards
                prequeue_site(clean_site_url(_c["website"]))

            list_open = True
            fail_streak = 0
            for i, (listing, c, coords, dist) in enumerate(new, start=1):
                r = build_row(kw, listing, c, coords, dist, lat, lng, postcode, place, state)
                if CLICK_EACH_CARD:
                    if not list_open:                    # a fallback page replaced the list: reload it
                        collect_cards(driver, kw, lat, lng)
                        list_open = True
                    d, list_open = open_by_click(driver, listing, r["business_name"])
                    apply_details(r, d)
                    fail_streak = fail_streak + 1 if d["status"] == "failed" else 0
                    if fail_streak >= 5:                 # 5 panels in a row would not open -> probably blocked
                        driver = cool_down(driver, rows, "5 business panels in a row failed to open")
                        fail_streak, list_open = 0, False
                else:
                    r["suburb"], r["biz_state"], r["biz_postcode"] = parse_address(r["address"])
                set_org(r)                               # provisional type from name/category/domain
                queue_email(r)                           # website text + email search runs in the background
                rows.append(r)
                append_live(r)                           # saved immediately, one by one
                since_excel += 1
                log(f"    {i}/{len(new)} {r['business_name'][:40]} | {r['details_status']} | {r['address'][:60]}")
                if since_excel >= SAVE_EXCEL_EVERY:
                    collect_email_results(rows)
                    save(rows)
                    since_excel = 0
                time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))
            mark_done(key)
            log(f"  location done | total saved: {len(rows)}")

            batch_count += 1
            if batch_count >= batch_target and n < len(todo) - 1:
                collect_email_results(rows)
                save(rows)
                since_excel = 0
                log(f"batch of {batch_count} locations done -> rest for Google")
                if PAUSE_MINUTES > 0:
                    pause(PAUSE_MINUTES * 60)
                batch_count = 0
                batch_target = random.randint(BATCH_MIN_ROWS, BATCH_MAX_ROWS)
        finished = True
        collect_email_results(rows, wait=True)           # all background website checks are done
        if FIND_EMAILS and EMAIL_BROWSER_FALLBACK:
            browser_email_pass(driver, rows)             # last resort in real Chrome for sites with no email / not opening
    except KeyboardInterrupt:
        log("Stopped by you (Ctrl+C). Saving...")
    except BlockedError as e:
        log(f"!! Still blocked after {MAX_BLOCK_RETRIES} retries ({e}). Everything is saved. Wait a few hours (or change network) and run again - it continues where it stopped.")
    finally:
        collect_email_results(rows)
        save(rows)
        try:
            driver.quit()
        except BaseException:
            pass
    if not finished:
        if EMAIL_POOL:
            EMAIL_POOL.shutdown(wait=False, cancel_futures=True)
        log(f"Saved {len(rows)} businesses. Run the script again to continue from where it stopped.")
        return
    collect_email_results(rows, wait=True)
    save(rows)
    if EMAIL_POOL:
        EMAIL_POOL.shutdown(wait=False)
    log(f"Done. {len(rows)} businesses, {sum(1 for r in rows if r.get('email'))} with email -> {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
