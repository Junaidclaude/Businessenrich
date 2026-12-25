"""
P2: split a person's name and work out their seniority, using ONLY what the website said.

    parse(name, role, role_text) -> dict(prefix, first_name, last_name, title, seniority, is_person, not_person_reason)

- prefix:      Dr / Prof / A/Prof / Mr / Ms / Mrs / Miss / Mx, as written (empty if none)
- first_name / last_name:  "Dr Bhavna Harilal Chawla" -> Bhavna / Chawla;  "Kathy Le Mesurier" -> Kathy / Le Mesurier;
               nicknames in brackets "(Dr Kay)" are left out. Middle names stay only in the full name.
- title:       the job title as written next to the name ("Senior Physiotherapist"); else the role found by the crawler
- seniority:   founder, owner, c_suite, partner, director, head, manager, senior, entry, staff, unknown
               (from the title words; nothing is guessed: no title -> unknown)
- is_person:   False for headings / groups the crawler mistook for a name ("Better Thinking Podcast",
               "Adolescent Psychiatrists", "Senior Physio") with the reason in not_person_reason.
               Such rows are only MARKED, never deleted.
No network, no database: pure functions (used by people_p2.py and by google_area.py for new people).
"""
import json
import re

SENIORITY = ["founder", "owner", "c_suite", "partner", "director", "head", "manager", "senior", "entry", "staff", "unknown"]

PREFIXES = {"dr": "Dr", "prof": "Prof", "professor": "Prof", "a/prof": "A/Prof", "assoc": "A/Prof",
            "associate": "A/Prof", "mr": "Mr", "mrs": "Mrs", "ms": "Ms", "miss": "Miss", "mx": "Mx"}
PARTICLES = {"de", "da", "di", "del", "della", "van", "von", "der", "den", "le", "la", "du", "al", "ar", "el",
             "bin", "binti", "ter", "ten", "st", "st."}

# words that are never part of a person's name: job words, headings, organisations
NOT_NAME = {
    # job / role words
    "partner", "contractor", "independent", "counsellor", "counsellors", "coach", "coaches", "minister", "chief",
    "executive", "officer", "dietitian", "dietitians", "physio", "physiotherapist", "physiotherapists", "therapist",
    "therapists", "psychiatrist", "psychiatrists", "psychologist", "psychologists", "manager", "director", "doctor",
    "doctors", "nurse", "nurses", "gp", "gps", "registrar", "specialist", "specialists", "worker", "consultant",
    "senior", "established", "holistic", "adolescent", "occupational", "clinical",
    # headings, things, organisations
    "podcast", "plan", "treatment", "psychological", "membership", "memberships", "industry", "place", "experts",
    "expert", "expertise", "relationship", "elements", "medicine", "foundations", "social", "degree", "higher",
    "led", "listen", "better", "thinking", "inclusive", "employment", "committee", "experience", "form", "bank",
    "board", "nomination", "governance", "health", "centre", "center", "service", "services", "team", "group",
    "council", "office", "clinic", "community", "mental", "australia", "australian", "about", "contact", "our",
    "policy", "privacy", "news", "program", "programs", "support", "care", "home", "page", "member", "members",
    "meet", "people", "staff", "foundation", "institute", "association", "network", "hospital", "practice",
    "medical", "partners", "annual", "report", "general", "youth", "family", "families", "wellbeing",
    "psychology", "counselling", "therapy", "book", "online", "appointment", "read", "more", "learn", "click",
    "here", "welcome", "region", "national", "government", "department", "university", "college", "school",
    "limited", "ltd", "inc", "trust", "fund", "the", "and", "of", "for", "with", "street", "road", "level", "suite",
    # business types / services / page parts seen as "names" in website visits (2026-12: "Meihana Consulting",
    # "Reiki Master", "Cancer Rehabilitation", "At Berry Physiotherapy", "Jobs Kiama")
    "consulting", "consultancy", "consultants", "rehabilitation", "rehab", "cancer", "reiki", "master",
    "physiotherapy", "chiropractic", "osteopathy", "podiatry", "dental", "dentistry", "pharmacy", "nutrition",
    "hypnotherapy", "psychotherapy", "coaching", "training", "academy", "studio", "solutions", "wellness", "fitness",
    "pilates", "yoga", "massage", "injury", "clinics", "centres", "healthcare", "jobs", "careers", "vacancies", "at",
    "appointments", "bookings", "enquiries", "testimonials", "reviews", "blog", "events", "gallery", "resources",
    "ndis", "disability", "collective", "hub", "company", "pty", "agency", "enterprises", "holdings", "zealand",
    "aotearoa", "insurance", "legal", "accounting", "realty", "properties", "construction", "builders", "plumbing",
    "electrical", "automotive", "salon", "cafe", "restaurant", "sleep",
}
# written AFTER a name ("Dr Alice Faulkner Dr", "Jane Smith PhD"): not part of the name. Only taken off while 2 words
# stay; the short ones that are also surnames (Ma, Ba) only when written in capitals ("MA").
TRAILING_TITLES = {"dr", "prof", "phd", "md", "mbbs", "mbchb", "bsc", "msc", "mba", "hons", "fracgp", "franzcp",
                   "fracp", "fracs", "ranzcp", "maps", "faps", "mnzac", "nzac", "mnzps", "nzrp", "cpa", "esq", "jr", "sr"}
TRAILING_CAPS_ONLY = {"ma", "ba", "jp", "rn"}

# a title found next to a name is only used if it has one of these job words (else it's a tagline like "kind, calm")
JOB_WORDS = re.compile(
    r"psycholog|therap|physio|\bgp\b|practitioner|doctor|nurse|manager|director|officer|founder|owner|\bceo\b|"
    r"dietitian|counsel|coach|worker|physician|specialist|consultant|administrat|principal|partner|chair|board|"
    r"\bhead\b|\blead\b|registrar|psychiatr|clinician|reception|geriatric|assistant|coordinator|chiropract|osteo|"
    r"podiatr|audiolog|pharmac|dentist|surgeon|educator|scientist|physiolog|executive|president|proprietor|"
    r"naturopath|massage|social work|supervisor|trainer|instructor|teacher|advisor|adviser|accountant|lawyer|"
    r"solicitor|engineer|architect|agent|broker|technician|optometr|midwife|paramedic", re.I)

LEVELS = [  # first match wins (most senior first)
    ("founder",  r"\b(co-?founder|founder|founding (director|partner|member))\b"),
    ("owner",    r"\b(owner|proprietor)\b"),
    ("c_suite",  r"\b(ceo|cfo|coo|cto|cmo|cio|chief [a-z ]*officer|chief executive|managing director|president|"
                 r"chair(man|woman|person)?)\b"),
    ("partner",  r"\bpartner\b"),
    ("director", r"\b(director|board member)\b"),
    ("head",     r"\b(head|principal|lead)\b"),
    ("manager",  r"\bmanager\b"),
    ("senior",   r"\bsenior\b"),
    ("entry",    r"\b(provisional|graduate|intern|trainee|registrar|assistant|student|junior)\b"),
]


def _clean_tok(t):
    return t.lower().strip(".,'’:;\"")


def split_name(name):
    """-> (prefix, first, last, tokens_without_prefix)"""
    s = re.sub(r"\([^)]*\)", " ", name or "")          # nicknames "(Dr Kay)", "(Pavi)"
    s = re.sub(r"\s+", " ", s).strip(" ,-–—|")
    toks = s.split()
    prefix = []
    while toks:
        t = _clean_tok(toks[0])
        if t == "a/prof" or (t in ("assoc", "associate") and len(toks) > 1 and _clean_tok(toks[1]).startswith("prof")):
            prefix.append("A/Prof")
            toks = toks[1:] if t == "a/prof" else toks[2:]
        elif t in PREFIXES:
            prefix.append(PREFIXES[t])
            toks = toks[1:]
        else:
            break
    if not toks:
        return " ".join(prefix), "", "", []
    while len(toks) > 2:                                # titles written after the name
        t = _clean_tok(toks[-1])
        if t in TRAILING_TITLES or (t in TRAILING_CAPS_ONLY and toks[-1].strip(".,").isupper()):
            toks = toks[:-1]
        else:
            break
    first, last = "", ""
    i = next((k for k, t in enumerate(toks) if _clean_tok(t) in PARTICLES and k < len(toks) - 1), None)
    if i is not None:
        first, last = " ".join(toks[:1]) if i > 0 else "", " ".join(toks[i:])
    elif len(toks) == 1:
        last = toks[0]
    else:
        first, last = toks[0], toks[-1]
    return " ".join(prefix), first.strip(".,"), last.strip(".,"), toks


def not_person_reason(name, prefix, toks):
    if not toks:
        return "no name"
    words = [_clean_tok(t) for t in toks]
    hit = [w for w in words if w in NOT_NAME]
    if hit:
        return f"not a name word: {hit[0]}"
    plural = [w for w in words if re.search(r"(ists|ians|apists)$", w)]
    if plural:
        return f"a group, not a person: {plural[0]}"
    if len(toks) < 2 and not prefix:
        return "only one word"
    return ""


def title_of(name, role, role_text):
    """the job title written right after the name ("Name — Senior Physiotherapist"), else the crawler's role"""
    role = (role or "").strip()
    text = (role_text or "").strip()
    found = ""
    if text.startswith("JSON-LD"):
        try:
            found = json.loads(text.split(":", 1)[1]).get("jobTitle") or ""
        except (ValueError, AttributeError, IndexError):
            found = ""
    elif name and text.lower().startswith(name.lower()):
        rest = text[len(name):].strip()
        m = re.match(r"^([\s—–\-|:,(]+)(.*)$", rest)
        if m:
            found = m.group(2)
            if "(" in m.group(1):                      # "Dr X (GP)": only what is inside the brackets
                found = found.split(")")[0]
            found = found.split(" | ")[0].strip(" ,.;)")
    found = found[:120].strip()
    if found and (not JOB_WORDS.search(found) or len(found.split()) > 10 or re.search(r"\b(is|was|has|joined|bachelor|master|diploma|degree)\b", found, re.I)):
        found = ""                                     # a tagline or a sentence, not a job title
    if not found and role.lower() != "unknown":
        found = role
    if found.isupper():                                # "CLINICAL PSYCHOLOGIST" -> "Clinical Psychologist", keep "GP", "CEO"
        found = " ".join(w if len(w) <= 3 else w.title() for w in found.split())
    return found


def seniority_of(title):
    t = (title or "").lower()
    if not t:
        return "unknown"
    for level, rx in LEVELS:
        if re.search(rx, t):
            return level
    return "staff"


def parse(name, role="", role_text=""):
    prefix, first, last, toks = split_name(name)
    reason = not_person_reason(name, prefix, toks)
    title = title_of(name, role, role_text)
    if reason:                       # a heading / group: no name parts, no level
        first = last = ""
        return {"prefix": prefix, "first_name": "", "last_name": "", "title": title, "seniority": "unknown",
                "is_person": False, "not_person_reason": reason}
    return {"prefix": prefix, "first_name": first, "last_name": last, "title": title,
            "seniority": seniority_of(title), "is_person": not reason, "not_person_reason": reason}


if __name__ == "__main__":
    for n, r, t in [("Dr Bhavna Harilal Chawla", "unknown", "Dr Bhavna Harilal Chawla"),
                    ("Kathy Le Mesurier", "Senior Manager", "Kathy Le Mesurier — Senior Manager NDIS and Service Development"),
                    ("Prof Deepa Singhal", "unknown", "A/Prof Deepa Singhal"),
                    ("Dr Olukayode Fowosere (Dr Kay)", "General Practitioner", 'JSON-LD Person: {"name": "x", "jobTitle": "General Practitioner"}'),
                    ("Better Thinking Podcast", "Psychologist", "Better Thinking Podcast — Listen now"),
                    ("Adolescent Psychiatrists", "Clinical Psychologist", ""),
                    ("Bobbie Dawson", "Senior Psychologist", "Bobbie Dawson — curious, enthusiastic, resourceful"),
                    ("Dr De Silva", "unknown", "Dr De Silva graduated in 2004.")]:
        print(n, "->", parse(n, r, t))


# ---------------- P2b: same person written in different ways (only used WITHIN one company) ----------------
def _norm(s):
    import unicodedata
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower())


def name_key(name):
    """-> (tokens without prefix / nicknames, nickname list) all normalised; [] if no usable name"""
    _, _, _, toks = split_name(name)
    nick = [_norm(n) for n in re.findall(r"\(([^)]*)\)", name or "")]
    nick = [n for n in nick if n and n not in PREFIXES]
    nick += [_norm(t) for n in re.findall(r"\(([^)]*)\)", name or "") for t in n.split() if _norm(t) not in PREFIXES]
    return [_norm(t) for t in toks if _norm(t)], [n for n in nick if n]


def same_person(a, b):
    """True when two names at the SAME company are surely one person:
       1. same letters ignoring spaces / dots / hyphens ("Chun Fai Wong" = "Chun-fai Wong")
       2. same first name and same last word ("Olukayode Farouk Fowosere" = "Olukayode Fowosere")
       3. same last word and the first name is the other's nickname ("Pavi Pathiranage" = "Pavithra (Pavi) Pathiranage")
       4. one name is the start of the other, 2+ words ("Wai Hang" = "Wai Hang Lam")
       Different first names (e.g. "Sam" / "Samsudeen") are NOT joined: that could be two people."""
    ta, na = name_key(a)
    tb, nb = name_key(b)
    if len(ta) < 2 or len(tb) < 2:
        return False
    if "".join(ta) == "".join(tb):
        return True
    if ta[-1] == tb[-1] and (ta[0] == tb[0] or ta[0] in nb or tb[0] in na):
        return True
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return long_[:len(short)] == short
