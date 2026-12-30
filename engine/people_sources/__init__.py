"""People sources of Admin > People finder: where a company's people are found. One module per source.

Every source module has:
    KEY        the value of people_find_jobs.source
    LABEL      what the admin dropdown shows (web/lib/peopleSources.ts lists the same sources)
    RUNS_ON    "server"  run by engine/people_find.py --serve (the server's cron, works with the PC off)
               "pc"      run by engine/people_find.py --linkedin on your PC (it needs your own browser login)
    COUNTRY    "" = any company, else only companies of that country ("NZ", "AU", "UK")
    NEEDS      engine/.env keys it needs (an API key); missing = the job stops with a message saying which
    find(company, ctx) -> result(...)
        company  dict: id, name, website_url, domain, country, state, postcode, suburb, abn, register_ids,
                 linkedin_urls (company pages known in social_profiles)
        ctx      dict shared by one run: env (the NEEDS values), and what the source keeps between companies
                 (a fetcher, a browser)

To add a source: write people_sources/<key>.py with the above, add it to SOURCES, add it to
web/lib/peopleSources.ts and to the source check of people_find_jobs (a small SQL file).
"""
import importlib
import re
import unicodedata
from difflib import SequenceMatcher

SOURCES = ["website", "linkedin", "register_nz", "register_au_abn", "register_uk"]


class Stop(Exception):
    """the whole run must stop (not just this company): a login wall, a key refused, a rate limit.
    fatal=True: it will not get better by itself (a key refused) -> the job fails; else it goes on next run"""

    def __init__(self, text, fatal=False):
        super().__init__(text)
        self.fatal = fatal


def load(key):
    if key not in SOURCES:
        raise KeyError(f"unknown people source {key!r}")
    return importlib.import_module(f"people_sources.{key}")


def result(people=None, detail="", company=None, status="done"):
    """status: done (looked, maybe 0 people) / skipped (nothing to look at: no website, other country) / failed"""
    return {"people": people or [], "detail": str(detail)[:300], "company": company or {}, "status": status}


def person(name, title="", confidence="medium", evidence_url="", linkedin_url="", role_text=""):
    return {"name": " ".join(str(name or "").split())[:120], "title": " ".join(str(title or "").split())[:160],
            "confidence": confidence, "evidence_url": evidence_url[:500], "linkedin_url": linkedin_url[:300],
            "role_text": " ".join(str(role_text or "").split())[:300]}


# --- names in registers: "SMITH, John Peter" / "SMITH, JOHN" -> "John Peter Smith" -----------------------------------

def _cap(word):
    w = word.lower()
    w = "-".join(p[:1].upper() + p[1:] for p in w.split("-"))
    w = "'".join(p[:1].upper() + p[1:] for p in w.split("'"))
    if re.match(r"^mc[a-z]", w, re.I):
        w = "Mc" + w[2:3].upper() + w[3:]
    return w


def first_last(name):
    """'SMITH, John Peter' -> 'John Peter Smith'; 'John SMITH' -> 'John Smith' (case fixed only when all capitals)"""
    n = " ".join(str(name or "").replace("\u00a0", " ").split())
    if "," in n:
        last, first = [s.strip() for s in n.split(",", 1)]
        n = f"{first} {last}".strip()
    words = n.split()
    if any(w.isupper() and len(w) > 1 for w in words) or n.islower():
        words = [_cap(w) for w in words]
    return " ".join(words)


# --- matching our company to a register entry -------------------------------------------------------------------------

COMPANY_WORDS = re.compile(
    r"\b(pty|proprietary|ltd|limited|inc|incorporated|llc|llp|plc|co|company|corporation|corp|group|holdings?|"
    r"the|and|nz|aus|australia|new zealand|trust|trustee|trading|as|t/a)\b")


def norm_company(name):
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9/ ]+", " ", s)
    s = COMPANY_WORDS.sub(" ", s)
    return " ".join(s.split())


def name_similarity(a, b):
    """0..1: how alike two company names are, ignoring Pty Ltd / Limited / punctuation"""
    x, y = norm_company(a), norm_company(b)
    if not x or not y:
        return 0.0
    if x == y:
        return 1.0
    return SequenceMatcher(None, x, y).ratio()


def best_match(company, candidates, name_of, postcode_of=None, min_score=0.88):
    """the candidate whose name is most like the company's (a same postcode adds 0.05); None below min_score"""
    best, best_score = None, 0.0
    for c in candidates:
        score = name_similarity(company.get("name", ""), name_of(c))
        if postcode_of and company.get("postcode") and str(postcode_of(c) or "") == str(company["postcode"]):
            score += 0.05
        if score > best_score:
            best, best_score = c, score
    return (best, round(best_score, 3)) if best is not None and best_score >= min_score else (None, round(best_score, 3))
