"""
social_filter.py - which social links are NOT the business's own profile, for every source.

    fix_handle(row)   -> the same row with the right handle for Facebook /pg/, /pages/ and /people/ links
    junk_reason(row)  -> "" (keep) or why the link is junk
    person_link(row, people) -> the person a LinkedIn /in/ profile belongs to (both names in the handle), or None

Junk = a link that is never the business's own page:
  * the website builder's / platform's own account in a site footer ("facebook.com/wix", "youtube.com/howyoutubeworks")
  * a share / login / post / video link instead of a profile ("twitter.com/intent", "instagram.com/accounts/login",
    "youtu.be/<video>", "instagram.com/p/<post>")
Links to a parent organisation (a hospital linking the health department's page) are NOT junk: they are kept.
Pure functions: no network, no database. Used by google_area.py (website visits) and overture_area.py (Overture load).
"""
import re
from urllib.parse import urlsplit

# accounts of website builders, link-in-bio tools and the platforms themselves (compared without - _ .)
PLATFORM_ACCOUNTS = {
    "wix", "wixcom", "wixstudio", "wixwebsites", "squarespace", "wordpress", "wordpressdotcom", "godaddy", "shopify",
    "weebly", "webflow", "jimdo", "duda", "strikingly", "site123", "carrd", "hostinger", "mailchimp", "canva",
    "linktree", "linktreeapp", "gomilkshake", "milkshake", "milkshakeapp", "howyoutubeworks", "youtube",
    "youtubecreators", "facebook", "facebookapp", "instagram", "twitter", "x", "linkedin", "google", "googlemaps",
    "googlemybusiness", "meta", "tiktok", "apple", "microsoft",
}
# first part of the path that is a page of the platform, not a profile
NOT_A_PROFILE = {
    "intent", "share", "sharer", "sharer.php", "sharearticle", "accounts", "login", "signup", "dialog", "plugins",
    "tr", "hashtag", "search", "explore", "home", "watch", "embed", "shorts", "playlist", "results", "p", "reel",
    "reels", "stories", "tv", "i", "feed", "posts", "privacy", "legal", "policies", "help", "about", "terms",
    "settings", "notifications", "messages", "marketplace", "photo.php", "story.php", "permalink.php",
}


def _flat(h):
    return re.sub(r"[-_.]", "", (h or "").lower().lstrip("@"))


def fix_handle(s):
    """facebook.com/pg/<name>/..., /pages/<name>/<id>, /people/<name>/<id>, /p/<Name-id>/: these are real pages;
    the handle is the page id (else the name), not 'pg' / 'pages' / 'people' / 'p'"""
    if not s or s.get("platform") != "facebook":
        return s
    segs = [x for x in urlsplit(s.get("url") or "").path.split("/") if x]
    if len(segs) >= 2 and segs[0].lower() in ("pg", "pages", "people", "p"):
        ids = [m.group(1) for x in segs[1:] for m in [re.search(r"(?:^|-)(\d{6,})$", x)] if m]
        return dict(s, handle=(ids[-1] if ids else segs[1]).lower())
    return s


def junk_reason(s):
    if not s:
        return "not a social link"
    h = (s.get("handle") or "").lower().lstrip("@")
    parts = urlsplit(s.get("url") or "")
    host = (parts.hostname or "").lower()
    if host == "youtu.be" or host.endswith(".youtu.be"):
        return "a video link, not a profile"
    if h in NOT_A_PROFILE:
        return f"not a profile page ({h})"
    if _flat(h) in PLATFORM_ACCOUNTS:
        return f"website builder / platform account ({h})"
    if len(h) < 2:
        return "no handle"
    return ""


def _norm(t):
    return re.sub(r"[^a-z]", "", (t or "").lower())


def person_link(s, people):
    """LinkedIn /in/<handle> -> the person dict whose first AND last name are both in the handle (one match only)"""
    if not s or s.get("platform") != "linkedin" or s.get("kind") != "person":
        return None
    h = _norm(s.get("handle"))
    hits = [p for p in people if len(_norm(p.get("first_name"))) >= 2 and len(_norm(p.get("last_name"))) >= 2
            and _norm(p.get("first_name")) in h and _norm(p.get("last_name")) in h]
    return hits[0] if len(hits) == 1 else None
