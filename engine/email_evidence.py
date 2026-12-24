"""
Where an email was found on a web page, for the email check (step 10 and the evidence points):
    page_url    the page
    method      mailto (a mailto: link) | jsonld (the site's structured data) | text (plain text on the page)
    page_type   footer (only in the page footer: it repeats on every page) | contact | about | other
    credit      the web designer's address: it comes right after "site by / designed by / powered by X", or X's
                name is in the address (an email that only shares a footer line with such words is not)
    context     the words around it (at most 200 characters)
Works only on a page the crawler has ALREADY fetched (google_area.visit_site): no network here.
summarise() turns them into ONE row per email of a site for the email_evidence table (engine/sql/email_check_3_2.sql);
email_validate.py reads them.
"""
import json
import os
import re
import sys
from urllib.parse import urlparse

import common as C

sys.path.insert(0, os.path.join(C.ROOT, "scripts"))
import pilot_enrich as PE  # noqa: E402

EMAIL_RE = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)*\.[a-z]{2,}", re.I)
CREDIT_RE = re.compile(
    r"\b(?:site|website|web\s*site|web\s*design|designed|design|developed|development|built|created|made|powered|"
    r"hosted|maintained|managed|seo|marketing)\s+(?:and\s+\w+\s+)?by\b", re.I)
CONTACT_WORDS = ("contact", "get-in-touch", "getintouch", "enquir", "reach-us", "find-us", "location")
ABOUT_WORDS = ("about", "team", "our-story", "who-we-are", "staff", "people", "meet-")
FOOTER_ATTR = re.compile(r"footer|colophon|contentinfo|site-info|copyright", re.I)


class EvidenceParser(PE.PageParser):
    """the crawler's own page parser, plus: which text blocks and mailto links sit inside a footer"""

    def __init__(self):
        super().__init__()
        self._foot = []                 # one flag per tag the parent keeps open (self._stack)
        self.mailto_at = []             # (address, in_footer, index of the next text block)

    def handle_starttag(self, tag, attrs):
        n = len(self._stack)
        super().handle_starttag(tag, attrs)
        if len(self._stack) > n:        # the parent opened this tag
            a = dict(attrs)
            attr = " ".join(str(a.get(k) or "") for k in ("class", "id", "role"))
            self._foot.append(tag == "footer" or bool(FOOTER_ATTR.search(attr)))
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            if href.lower().startswith("mailto:"):
                self.mailto_at.append((href[7:].split("?")[0], any(self._foot), len(self.blocks)))

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        del self._foot[len(self._stack):]

    def _flush(self, tag):
        before = len(self.blocks)
        super()._flush(tag)
        if len(self.blocks) > before:
            self.blocks[-1]["footer"] = any(self._foot)


def page_type(url):
    path = (urlparse(url).path or "/").lower()
    if any(w in path for w in CONTACT_WORDS):
        return "contact"
    if any(w in path for w in ABOUT_WORDS):
        return "about"
    return "other"


def _clean(e):
    return (e or "").strip().strip(".,;:()[]<>\"'").lower()


CREDIT_STOP = {"the", "and", "team", "web", "website", "websites", "design", "designs", "digital", "media", "creative",
               "agency", "studio", "studios", "group", "solutions", "services", "marketing", "online", "pty", "ltd", "our"}


def credit_for(text, email):
    """True when the text gives the web designer's credit to THIS email: it comes right after "site by X" (within 80
    characters, no other email in between), or X's name is part of the email (Pixel Fox Studio -> pixelfoxstudio.com.au)"""
    low = (text or "").lower()
    flat = re.sub(r"[^a-z0-9]", "", email)
    at = low.find(email)
    for m in CREDIT_RE.finditer(low):
        if 0 <= at and m.end() <= at:
            between = low[m.end():at]
            if len(between) <= 80 and not EMAIL_RE.search(between):
                return True
        seg = re.split(r"[|,;:\n]|\s[-\u2013\u2014]\s|[a-z0-9._%+\-]+@", low[m.end():m.end() + 60])[0]
        words = re.findall(r"[a-z0-9]+", seg)[:4]
        name = "".join(words)
        if (len(name) >= 5 and name in flat) or any(len(w) >= 4 and w not in CREDIT_STOP and w in flat for w in words):
            return True
    return False


def _snippet(text, email):
    i = text.lower().find(email)
    if i < 0:
        return text[:200]
    return text[max(0, i - 120): i + len(email) + 60][:200]


def _jsonld_emails(blobs):
    out = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k.lower() == "email" and isinstance(v, str):
                    out.append(_clean(v.removeprefix("mailto:")))
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for b in blobs:
        try:
            walk(json.loads(b))
        except ValueError:
            for m in re.finditer(r'"email"\s*:\s*"([^"]+)"', b, re.I):     # broken JSON: still read the email
                out.append(_clean(m.group(1).removeprefix("mailto:")))
    return out


def find_evidence(page_url, html):
    """[{email, page_url, method, page_type, in_footer, credit, context}] for every email on this page
    (one row per email and method)"""
    p = EvidenceParser()
    p.feed(html)
    p.close()
    ptype = page_type(page_url)
    rows = {}

    def add(email, method, in_footer, context, around=""):
        if not EMAIL_RE.fullmatch(email or ""):
            return
        key = (email, method)
        credit = credit_for(around, email)
        old = rows.get(key)
        if old:                         # seen twice: in the main part beats the footer; a credit is kept
            old["in_footer"] = old["in_footer"] and in_footer
            old["credit"] = old["credit"] or credit
            return
        rows[key] = {"email": email, "page_url": page_url[:500], "method": method, "in_footer": in_footer,
                     "credit": credit, "context": (context or "")[:200]}

    for addr, in_footer, at in p.mailto_at:
        e = _clean(addr)
        near = " ".join(b["text"] for b in p.blocks[max(0, at - 1): at + 2])
        add(e, "mailto", in_footer, _snippet(near, e), near)
    for b in p.blocks:
        for m in EMAIL_RE.finditer(b["text"]):
            e = _clean(m.group(0))
            add(e, "text", bool(b.get("footer")), _snippet(b["text"], e), b["text"])
    for e in _jsonld_emails(p.jsonld):
        add(e, "jsonld", False, "")
    for r in rows.values():
        r["page_type"] = "footer" if r["in_footer"] else ptype
    return list(rows.values())


_PAGE_RANK = {"contact": 0, "about": 1, "other": 2, "footer": 3}
_METHOD_RANK = {"mailto": 0, "jsonld": 1, "text": 2}


def summarise(rows):
    """find_evidence rows of one site -> ONE row per email (keeps the table small): the best page (a designer credit
    first, else a contact / about page, mailto first) + every way and every kind of page it was found on"""
    by_email = {}
    for r in rows:
        by_email.setdefault(r["email"], []).append(r)
    out = []
    for email, rs in by_email.items():
        best = min(rs, key=lambda r: (not r["credit"], _PAGE_RANK.get(r["page_type"], 2), _METHOD_RANK.get(r["method"], 2)))
        out.append({"email": email, "page_url": best["page_url"], "method": best["method"], "page_type": best["page_type"],
                    "methods": sorted({r["method"] for r in rs}), "page_types": sorted({r["page_type"] for r in rs}),
                    "pages": min(len({r["page_url"] for r in rs}), 32000), "in_footer": all(r["in_footer"] for r in rs),
                    "credit": any(r["credit"] for r in rs), "context": (best["context"] or "")[:120]})
    return out
