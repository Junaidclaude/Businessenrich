"""
google_area.py - Phase C: Google Maps search on chosen locations (where Overture is already loaded), a polite visit
of each business website, then one decision per Google result: UPDATE / ENRICH (merge) / REVIEW / NEW.

    python engine/google_area.py --locations 1764,1897,1796 --keyword "mental health" --dry-run
    python engine/google_area.py --locations 1764,1897,1796 --keyword "mental health" --apply
    python engine/google_area.py --locations 1764,1897,1796 --keyword "mental health" --apply --rescrape

--dry-run  scrapes Google + visits websites, decides, prints, writes NOTHING to Supabase. The scrape is cached in
           engine/state/google_cache/ so --apply (within 24 h) does not search Google a second time.
--rescrape ignore the cache (used for the second run that checks for duplicates).

Google part   = engine/maps_scraper_engine.py (COPY of maps_scraper_full.py; the original is never edited).
               Countries: Australia (AU) and New Zealand (NZ); one country per run (the location's country).
               Search text: "<keyword> in <place> <STATE> <postcode>, Australia" at the location's point
               (NZ: "<keyword> in <place> [<region>] <postcode>, New Zealand"; Google asked with gl=nz).
               Results without coordinates, outside the country or farther than --radius-km are DROPPED (counted).
               If Google shows a captcha / block page the run STOPS (no tricks, no retry).
Website visit = the polite fetcher of scripts/pilot_enrich.py: robots.txt for every page, >= 2 s between requests
               to one site, 15 s timeout, max 6 pages, honest User-Agent, SSL checks on, no browser, no login.
               Only e-mails written on the pages (strict check, nothing guessed); social links (Facebook,
               Instagram, LinkedIn, X, YouTube: URL only; LinkedIn is never fetched); people names + role with the
               page they were seen on (testimonial / review blocks skipped; role only if the page says it).
Decision      (same strict rules as merge_dryrun.py):
   UPDATE  same google_place_key already in the database -> Google listing fields refreshed, empty fields filled,
           different values -> field_sources + conflict list (existing value kept).
   ENRICH  matches an Overture row (unique phone <= 500 m, unique domain <= 500 m, or name >= 0.90 / <= 50 m /
           >= 2 shared words) -> Google row inserted and merged (merge_apply.do_merge: source both, empty fields
           filled from Overture, conflicts to field_sources, Overture row merged_into_id, business_merges row).
   REVIEW  unsure match -> Google row inserted as a NEW business + a business_merges row with status 'review'
           (nothing merged).
   NEW     no match -> new business, source google.
"""

import argparse
import csv
import datetime as dt
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict

import people_names as PN
import social_filter as SF

import common as C
import overture_area as OA
import overture_collector as OC
import merge_dryrun as MD
import merge_apply as MA
import import_google_file as IG
import email_evidence as EE

sys.path.insert(0, os.path.join(C.ROOT, "scripts"))
import pilot_enrich as PE  # noqa: E402

PE.USER_AGENT = ("scrping-engine/0.1 (checks public business contact pages; obeys robots.txt; "
                 "max 6 pages per site; python-urllib)")
CACHE_DIR = os.path.join(C.STATE_DIR, "google_cache")
BACKUP_DIR = os.path.join(C.ROOT, "data", "backups")
SOCIAL_FETCH_NEVER = ("linkedin.com",)
SOCIAL_HOSTS = ("facebook.com", "fb.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "youtube.com",
                "youtu.be")
LISTING_FIELDS = ["google_category", "rating", "review_count", "hours", "business_status", "plus_code",
                  "price_level", "maps_url"]
CONTACT_FIELDS = ["phone", "phone_e164", "website_url", "domain", "address", "suburb", "postcode"]

# Countries Google can be searched in. One country per run (the worker runs one location at a time).
NZ_BOX = (-47.6, -34.0, 166.0, 179.0)   # lat min, lat max, lng min, lng max (North, South and Stewart Island)
COUNTRIES = {"AU": {"name": "Australia", "cc": "au", "dial": "61", "box": IG.AU_BOX},
             "NZ": {"name": "New Zealand", "cc": "nz", "dial": "64", "box": NZ_BOX}}
CTRY = dict(COUNTRIES["AU"], code="AU")  # the country of THIS run (set in main from the locations)
NZ_TAIL_RE = re.compile(r"(?:^|,)\s*([^,]+?)\s+(\d{4})\s*$")   # '..., Nelson 7010' (no state in NZ addresses)
# directory / booking sites given as a "website" on Google (NZ; the Australian ones are in overture_collector)
DIRECTORY_SITES = ("yellow.co.nz", "finda.co.nz", "nzdirectory.co.nz", "localist.co.nz", "zenbu.co.nz",
                   "neighbourly.co.nz", "trademe.co.nz", "nocowboys.co.nz", "builderscrack.co.nz",
                   "healthpoint.co.nz", "menu.co.nz", "tripadvisor.co.nz", "google.co.nz", "airbnb.co.nz")


def excluded_site(dom):
    return OC.is_excluded(dom) or any(dom == x or dom.endswith("." + x) for x in DIRECTORY_SITES)


def phone_store(raw):
    """phone text -> E.164 for STORAGE in the run's country (toll-free numbers kept; the merge never matches them).
    Australia: the old rules (import_google_file.phone_e164)."""
    if CTRY["code"] == "AU":
        return IG.phone_e164(raw)
    s, cc = str(raw or "").strip(), CTRY["dial"]
    d = re.sub(r"\D", "", s)
    if not d:
        return ""
    if s.startswith("+"):
        num = d
    elif d.startswith("00"):
        num = d[2:]
    elif d.startswith(cc) and len(d) >= 10:
        num = d
    elif d.startswith("0"):
        num = cc + d[1:]
    else:
        return ""
    return "+" + num if re.fullmatch(r"[0-9]{8,15}", num) else ""


def parse_addr(MS, addr):
    """(suburb, state, postcode) of a Google address. NZ addresses have no state: '..., Nelson 7010, New Zealand'."""
    if CTRY["code"] == "AU":
        return MS.parse_address(addr)
    a = re.sub(r",\s*(new zealand|aotearoa)\s*\.?\s*$", "", addr or "", flags=re.I).strip()
    m = NZ_TAIL_RE.search(a)
    return (m.group(1).strip(), "", m.group(2)) if m else ("", "", "")


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


# words that show a "name" found on a page is not a person (headings, buttons, organisations)
NOT_PERSON = {"committee", "experience", "form", "bank", "board", "nomination", "chair", "governance", "lived",
              "health", "centre", "center", "service", "services", "team", "group", "council", "office", "clinic",
              "community", "mental", "australia", "australian", "canberra", "act", "about", "contact", "our",
              "policy", "privacy", "news", "program", "programs", "support", "care", "home", "page", "member",
              "members", "meet", "people", "staff", "foundation", "institute", "association", "network",
              "hospital", "practice", "medical", "partners", "annual", "report", "general", "youth", "family",
              "families", "wellbeing", "psychology", "counselling", "therapy", "book", "online", "appointment",
              "read", "more", "learn", "click", "here", "welcome", "region", "national", "state", "government",
              "department", "university", "college", "school", "limited", "ltd", "inc", "trust", "fund", "the",
              "and", "of", "for", "new", "south", "wales", "street", "road", "level", "suite", "zealand",
              "aotearoa"}


def is_person(p):
    toks = [t.lower().strip(".,'’") for t in re.sub(r"^(Dr|Prof|Mr|Ms|Mrs|Miss)\.?\s+", "", p["name"]).split()]
    return len(toks) >= 2 and not any(t in NOT_PERSON for t in toks)


def people_of(r):
    """people found on the website that are really people (headings / job titles / company names left out:
    this file's word list and the person check of people_names.py)"""
    return [p for p in (r["crawl"].get("people") or []) if is_person(p) and PN.parse(p["name"])["is_person"]]


def _addr(v):
    v = re.sub(r"[^a-z0-9 ]+", " ", str(v or "").lower())
    v = re.sub(r"\b(australia|new zealand|aotearoa|act|nsw|vic|qld|sa|wa|tas|nt)\b|\b\d{4}\b", " ", v)
    return " ".join(v.split())


def same_val(f, a, b):
    """same value, ignoring formatting (phone formats, address with / without suburb + state + country)"""
    if f == "phone":
        pa = phone_store(a)
        return bool(pa) and pa == phone_store(b) or MA.same(f, a, b)
    if f == "address":
        x, y = _addr(a), _addr(b)
        return x == y or (x and y and (x in y or y in x))
    if f == "suburb":
        return str(a).strip().lower() == str(b).strip().lower()
    return MA.same(f, a, b) or norm(a).lower() == norm(b).lower()


# ============================================================================================== website visit
def social_links(parser, page_url):
    out = []
    for href, _ in parser.links:
        u = PE.urljoin(page_url, href.strip())
        host = PE.urlparse(u).netloc.lower()
        if not any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS):
            continue
        s = SF.fix_handle(C.L.social_row(u, None))
        if not s or s["platform"] not in ("facebook", "instagram", "linkedin", "x", "youtube"):
            continue
        if SF.junk_reason(s):              # builder / platform accounts, share / login / post / video links
            continue
        s.update(source="website_crawl", source_url=page_url)
        out.append(s)
    return out


_EVIDENCE_TABLE = None


def evidence_table():
    """True once engine/sql/email_check_3_2.sql made the email_evidence table (asked once per run)"""
    global _EVIDENCE_TABLE
    if _EVIDENCE_TABLE is None:
        try:
            import run_sql
            with run_sql.connect() as pg:
                _EVIDENCE_TABLE = bool(pg.execute("select to_regclass('public.email_evidence')").fetchone()[0])
        except Exception:  # noqa: BLE001 - no table / no connection: the evidence is simply not saved
            _EVIDENCE_TABLE = False
    return _EVIDENCE_TABLE


def visit_site(fetcher, website):
    """Polite visit (pilot_enrich rules). Returns dict(status, pages, emails, people, socials, evidence, detail).
    evidence = where each email was found (page, mailto / text / JSON-LD, page type, designer credit): from the
    pages fetched here, nothing extra is fetched."""
    res = {"status": "", "pages": 0, "emails": [], "people": [], "socials": [], "evidence": [], "detail": "",
           "final_url": website}
    try:
        if not fetcher.allowed(website):
            res.update(status="blocked_robots", detail="robots.txt disallows our user-agent")
            return res
        final_url, ctype, html = fetcher.get(website)
    except Exception as e:  # noqa: BLE001 - reported, not hidden
        res.update(status="unreachable", detail=f"{type(e).__name__}: {e}"[:150])
        return res
    res["final_url"] = final_url
    host = PE.bare_host(final_url)
    pages = [(final_url, ctype, html)]
    p0 = PE.PageParser()
    if "html" in ctype.lower():
        p0.feed(html)
        p0.close()
        low = (" ".join(b["text"] for b in p0.blocks) + " " + html[:200_000]).lower()
        if any(ph in low for ph in PE.PARKED_PHRASES):
            res.update(status="failed", pages=1, detail="parked domain")
            return res
        for link in PE.pick_links(p0, final_url, host):
            try:
                if not fetcher.allowed(link):
                    continue
                u, ct, h = fetcher.get(link)
                if PE.bare_host(u) == host:
                    pages.append((u, ct, h))
            except Exception:  # noqa: BLE001 - one sub-page failing is fine
                pass
    seen_people, seen_social = {}, set()
    for u, ct, h in pages:
        if "html" not in ct.lower():
            continue
        pp = PE.PageParser()
        pp.feed(h)
        pp.close()
        emails, _ = PE.extract_contacts(pp, h)
        for e in emails:
            v = IG.valid_email(e)                 # strict: real TLD, no image names, no glued text
            if v and v not in res["emails"] and "@2x" not in v:
                res["emails"].append(v)
        try:
            res["evidence"] += EE.find_evidence(u, h)
        except Exception:  # noqa: BLE001 - evidence is extra: a page it cannot read must not stop the visit
            pass
        for person in PE.extract_people(pp, u):   # testimonial / review blocks are skipped inside
            key = re.sub(r"^(dr|prof|mr|ms|mrs|miss)\.?\s+", "", person["name"].lower())
            if key in seen_people:
                if seen_people[key]["role"] == "unknown" and person["role"] != "unknown":
                    seen_people[key].update(person)
                continue
            seen_people[key] = person
        for s in social_links(pp, u):
            k = (s["platform"], s["handle"])
            if k not in seen_social:
                seen_social.add(k)
                res["socials"].append(s)
    res["people"] = list(seen_people.values())
    res["pages"] = len(pages)
    res["status"] = "ok"
    return res


# ============================================================================================== Google part
def scrape_location(MS, driver, loc, keyword, radius_km, zoom, fetcher, site_cache, say):
    if CTRY["code"] == "AU":
        query = f"{keyword} in {loc['city']} {loc['state']} {loc['postcode']}, Australia"
    else:   # NZ: the region only when it is not the same as the place ('Nelson Nelson')
        region = loc.get("state") or ""
        place = loc["city"] if region.strip().lower() in ("", loc["city"].strip().lower()) else f"{loc['city']} {region}"
        query = f"{keyword} in {place} {loc['postcode']}, {CTRY['name']}"
    say(f"  Google search: '{query}' at {loc['latitude']},{loc['longitude']} zoom {zoom}")
    MS.CUR.update(country=CTRY["name"], cc=CTRY["cc"])
    box, outside = CTRY["box"], f"outside {CTRY['name']}"
    t0 = time.time()
    cards = MS.collect_cards(driver, keyword, loc["latitude"], loc["longitude"], query=query, zoom=zoom)
    results, dropped = [], Counter()
    for pos, (key_url, c) in enumerate(cards.items(), start=1):
        m = IG.KEY_RE.search(c.get("full_href") or key_url)
        if not m:
            dropped["no place key"] += 1
            continue
        coords = MS.listing_coords(c.get("full_href") or key_url)
        if not coords:
            dropped["no coordinates"] += 1
            continue
        lat, lng = coords
        if not (box[0] <= lat <= box[1] and box[2] <= lng <= box[3]):
            dropped[outside] += 1
            continue
        dist = OA.km_fast(loc["latitude"], loc["longitude"], lat, lng)
        if dist > radius_km:
            dropped[f"outside radius ({radius_km:g} km)"] += 1
            continue
        name = MS.clean_name(c.get("name", ""))
        d, _ = MS.open_by_click(driver, key_url, name)
        if MS.is_blocked(driver):
            raise MS.BlockedError("Google captcha / unusual-traffic page")
        addr = d.get("address", "")
        last = addr.rsplit(",", 1)[-1].strip().lower().rstrip(".") if addr else ""
        if last in MS.ALL_COUNTRY_WORDS and last != CTRY["name"].lower():  # address names another country
            dropped[outside] += 1
            continue
        addr = MS.ensure_country(addr, CTRY["name"])                   # same as the original scraper
        card = MS.parse_card(c)
        suburb, st, pc = parse_addr(MS, addr)
        site = d.get("website") or c.get("website") or ""
        results.append({
            "google_place_key": m.group(1).lower(), "name": name, "maps_url": key_url,
            "latitude": lat, "longitude": lng, "distance_km": round(dist, 2), "position": pos,
            "google_category": d.get("category") or card.get("category", ""),
            "phone": d.get("phone") or card.get("phone", ""), "website_url": MS.clean_site_url(site) if site else "",
            "address": addr, "suburb": suburb, "state": st or loc["state"], "postcode": pc,
            "rating": d.get("rating") if d.get("rating") != "" else None,
            "review_count": d.get("review_count") if d.get("review_count") != "" else None,
            "hours": d.get("hours", ""), "business_status": d.get("business_status", ""),
            "plus_code": d.get("plus_code", ""), "price_level": d.get("price_level", ""),
            "details_status": d.get("status", "failed")})
        time.sleep(random.uniform(MS.DELAY_MIN, MS.DELAY_MAX))
    t_google = time.time() - t0
    try:
        driver.quit()                          # Chrome is not needed for the website visits
    except Exception:  # noqa: BLE001
        pass
    say(f"  Google: {len(cards)} listings, kept {len(results)}, dropped {dict(dropped)} ({t_google:.0f} s)")

    t1 = time.time()
    n_sites = 0
    for r in results:
        dom = OC.norm_domain(r["website_url"]) if r["website_url"] else ""
        r["domain"] = "" if (not dom or excluded_site(dom)) else dom
        if not r["website_url"]:
            r["crawl"] = {"status": "no_website", "emails": [], "people": [], "socials": [], "pages": 0}
            continue
        home = MS.home_url(r["website_url"]) or r["website_url"]
        if excluded_site(dom) or any(h in home for h in SOCIAL_HOSTS):
            r["crawl"] = {"status": "no_website", "emails": [], "people": [], "socials": [], "pages": 0,
                          "detail": "website is a social / directory page (not visited)"}
            continue
        if home not in site_cache:
            site_cache[home] = visit_site(fetcher, home)
            n_sites += 1
        r["crawl"] = site_cache[home]
    t_sites = time.time() - t1
    say(f"  websites visited {n_sites} ({t_sites:.0f} s)")
    return {"query": query, "results": results, "dropped": dict(dropped), "listings": len(cards),
            "seconds_google": round(t_google), "seconds_sites": round(t_sites), "scraped_at": now()}


# ============================================================================================== decisions
class Matcher:
    """The strict rules of merge_dryrun.py for ONE new Google result against all Overture rows (+ uniqueness)."""

    def __init__(self, db, country="AU"):
        ov = OA.get_all(db, "/businesses", {
            "select": "id,overture_id,name,phone,phone_e164,other_phones,domain,latitude,longitude,country",
            "source": "eq.overture", "merged_into_id": "is.null", "country": f"eq.{country}", "order": "id"},
            "read Overture businesses")
        gl = OA.get_all(db, "/businesses", {"select": "google_place_key,phone_e164,domain",
                                            "google_place_key": "not.is.null", "merged_into_id": "is.null",
                                            "order": "id"}, "read Google phones / domains")
        self.by_id = {o["id"]: o for o in ov}
        self.o_phone, self.o_dom, self.grid = defaultdict(set), defaultdict(set), defaultdict(list)
        for o in ov:
            nums = set(o["other_phones"] or []) | ({o["phone_e164"]} if o["phone_e164"] else
                                                    ({o["phone"]} if o["phone"] else set()))
            for n in nums:
                n2, _ = MD.e164(n, o["country"])
                if n2:
                    self.o_phone[n2].add(o["id"])
            if o["domain"] and not OC.is_excluded(o["domain"]):
                self.o_dom[o["domain"]].add(o["id"])
            if o["latitude"] is not None:
                self.grid[(int(o["latitude"] * 1000), int(o["longitude"] * 1000))].append(o)
        self.g_phone = defaultdict(set)
        self.g_dom = defaultdict(set)
        for g in gl:
            n, _ = MD.e164(g["phone_e164"], country)
            if n:
                self.g_phone[n].add(g["google_place_key"])
            if g["domain"]:
                self.g_dom[g["domain"]].add(g["google_place_key"])
        self.claimed = set()
        self.country = country

    def add_run_results(self, results):
        for r in results:
            n, _ = MD.e164(r["phone"], self.country)
            if n:
                self.g_phone[n].add(r["google_place_key"])
            if r["domain"]:
                self.g_dom[r["domain"]].add(r["google_place_key"])

    def match(self, r):
        """-> (decision, proposal or None). decision: enrich / review / new"""
        def prop(o, method, score, d, status, why):
            if o["id"] in self.claimed:
                status, why = "review", why + "; Overture row already claimed in this run"
            elif status == "auto":
                self.claimed.add(o["id"])
            return ("enrich" if status == "auto" else "review"), {
                "method": method, "score": score, "distance_m": round(d) if d is not None else "", "reason": why,
                "overture_business_id": o["id"], "overture_name": o["name"]}
        n, _ = MD.e164(r["phone"], self.country)
        if n:
            c = self.o_phone.get(n, set())
            if len(c) == 1 and len(self.g_phone.get(n, set())) <= 1:
                o = self.by_id[next(iter(c))]
                d = MD.meters(r["latitude"], r["longitude"], o["latitude"], o["longitude"])
                ok = d is not None and d <= MD.PHONE_DOMAIN_AUTO_M
                return prop(o, "phone", 1.0, d, "auto" if ok else "review",
                            "same phone, unique on both sides" + ("" if ok else f"; {d or 0:.0f} m apart (> 500 m)"))
        if r["domain"]:
            c = self.o_dom.get(r["domain"], set())
            if len(c) == 1 and len(self.g_dom.get(r["domain"], set())) <= 1:
                o = self.by_id[next(iter(c))]
                d = MD.meters(r["latitude"], r["longitude"], o["latitude"], o["longitude"])
                ok = d is not None and d <= MD.PHONE_DOMAIN_AUTO_M
                return prop(o, "domain", 1.0, d, "auto" if ok else "review",
                            "same website domain, unique on both sides" + ("" if ok else f"; {d or 0:.0f} m apart (> 500 m)"))
        ci, cj = int(r["latitude"] * 1000), int(r["longitude"] * 1000)
        best = None
        for i in range(ci - 2, ci + 3):
            for j in range(cj - 2, cj + 3):
                for o in self.grid.get((i, j), []):
                    d = MD.meters(r["latitude"], r["longitude"], o["latitude"], o["longitude"])
                    if d is None or d > MD.NAME_REVIEW["dist"]:
                        continue
                    s, sh = MD.name_score(r["name"], o["name"])
                    if sh < MD.NAME_REVIEW["words"] or s < MD.NAME_REVIEW["score"]:
                        continue
                    if best is None or (s, -d) > (best[1], -best[3]):
                        best = (o, s, sh, d)
        if best:
            o, s, sh, d = best
            auto = s >= MD.NAME_AUTO["score"] and d <= MD.NAME_AUTO["dist"] and sh >= MD.NAME_AUTO["words"]
            return prop(o, "name_geo", s, d, "auto" if auto else "review", f"name score {s}, {sh} shared words, {d:.0f} m")
        return "new", None


def google_values(r, locator):
    """the businesses columns this Google result gives"""
    emails = list(r["crawl"].get("emails") or [])
    loc = locator.find(r["latitude"], r["longitude"], r["postcode"] or None)
    st = r["crawl"]["status"]
    return {
        "name": r["name"], "google_category": r["google_category"], "phone": r["phone"],
        "phone_e164": phone_store(r["phone"]), "email": emails[0] if emails else "", "emails": emails,
        "website_url": r["website_url"], "domain": r["domain"], "address": r["address"], "suburb": r["suburb"],
        "state": r["state"], "postcode": r["postcode"], "country": CTRY["code"],
        "latitude": r["latitude"], "longitude": r["longitude"], "maps_url": r["maps_url"],
        "rating": r["rating"], "review_count": r["review_count"], "hours": r["hours"],
        "business_status": r["business_status"], "plus_code": r["plus_code"], "price_level": r["price_level"],
        "details_status": "ok" if r["details_status"] == "ok" else ("partial" if r["details_status"] == "partial" else "failed"),
        "location_id": loc["id"] if loc else None,
        "enrich_status": st if st in ("ok", "no_website", "unreachable", "blocked_robots", "failed") else "failed",
    }


def norm(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6f}".rstrip("0").rstrip(".")
    if isinstance(v, list):
        return "|".join(sorted(str(x).lower() for x in v))
    return str(v).strip()


def update_patch(old, gv):
    """UPDATE decision: listing fields refreshed, empty contact fields filled, emails added, conflicts listed."""
    patch, conflicts = {}, []
    for f in LISTING_FIELDS:
        if gv.get(f) not in ("", None) and norm(gv[f]) != norm(old.get(f)):
            patch[f] = gv[f]
    for f in CONTACT_FIELDS:
        nv, ov = gv.get(f), old.get(f)
        if nv in ("", None):
            continue
        if ov in ("", None):
            patch[f] = nv
        elif not same_val(f, ov, nv):
            conflicts.append({"field": f, "existing_value": ov, "google_value": nv})
    extra = [e for e in gv["emails"] if e not in (old.get("emails") or [])]
    if extra:
        patch["emails"] = list(old.get("emails") or []) + extra
        if not old.get("email"):
            patch["email"] = patch["emails"][0]
    if gv["enrich_status"] and gv["enrich_status"] != old.get("enrich_status"):
        patch["enrich_status"] = gv["enrich_status"]
    if old.get("location_id") is None and gv.get("location_id"):
        patch["location_id"] = gv["location_id"]
    return patch, conflicts


# ============================================================================================== main
def main():
    ap = argparse.ArgumentParser(description="Phase C: Google search + polite website visit + decide / merge")
    ap.add_argument("--locations", required=True, help="location ids, e.g. 1764,1897,1796")
    ap.add_argument("--keyword", default="mental health")
    ap.add_argument("--radius-km", type=float, default=5.0)
    ap.add_argument("--zoom", type=int, default=13)
    ap.add_argument("--cover-km", type=float, default=None,
                    help="neighbours within this distance count as 'covered' (default: the same as --radius-km)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    ap.add_argument("--rescrape", action="store_true")
    a = ap.parse_args()
    C.utf8_console()
    say = C.say
    say(f"MODE: {'APPLY (writes to Supabase)' if a.apply else 'DRY RUN (writes NOTHING to Supabase)'}")
    db = C.connect()
    ids = [int(x) for x in a.locations.split(",")]
    locs = OA.get_all(db, "/location_status", {"select": "*", "location_id": "in.(" + ",".join(map(str, ids)) + ")",
                                               "order": "location_id"}, "read locations")
    locs = sorted(locs, key=lambda l: ids.index(l["location_id"]))
    for l in locs:
        if not l["overture_release"]:
            C.stop(f"location {l['location_id']} {l['city']} is not Overture done")
    countries = sorted({l["country"] for l in locs})
    if len(countries) != 1:
        C.stop(f"one country per run, these locations are in {countries}: run them separately")
    if countries[0] not in COUNTRIES:
        C.stop(f"Google search is not set up for country {countries[0]} (only {', '.join(COUNTRIES)})")
    CTRY.clear()
    CTRY.update(COUNTRIES[countries[0]], code=countries[0])
    say(f"country: {CTRY['name']} (Google gl={CTRY['cc']})")
    say("locations: " + "; ".join(f"#{l['location_id']} {l['city']} {l['state']} {l['postcode']}" for l in locs))
    size0 = C.db_size_mb(db)
    say(f"database size now {size0} MB (limit {C.SIZE_LIMIT_MB} MB)")

    # ---------------------------------------------------------------- scrape (or cache)
    os.makedirs(CACHE_DIR, exist_ok=True)
    kw_slug = re.sub(r"\W+", "_", a.keyword.lower()).strip("_")
    scraped, driver, MS, fetcher, site_cache = {}, None, None, PE.Fetcher(), {}
    try:
        for l in locs:
            cpath = os.path.join(CACHE_DIR, f"loc_{l['location_id']}_{kw_slug}.json")
            if not a.rescrape and os.path.exists(cpath) and time.time() - os.path.getmtime(cpath) < 24 * 3600:
                with open(cpath, encoding="utf-8") as fh:
                    scraped[l["location_id"]] = json.load(fh)
                say(f"#{l['location_id']} {l['city']}: using the scrape from {scraped[l['location_id']]['scraped_at']} (cache)")
                continue
            if MS is None:
                import maps_scraper_engine as MS_mod
                MS = MS_mod
            say(f"#{l['location_id']} {l['city']}: opening a fresh Chrome (a window will appear), scraping ...")
            driver = MS.make_driver()          # one Chrome per location; closed right after its Google part
            try:
                res = scrape_location(MS, driver, l, a.keyword, a.radius_km, a.zoom, fetcher, site_cache, say)
            except MS.BlockedError as e:
                C.stop(f"Google is blocking ({e}). Stopped; nothing was retried or worked around. Try again later.")
            scraped[l["location_id"]] = res
            tmp = cpath + ".partial"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, default=str)
            os.replace(tmp, cpath)
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:  # noqa: BLE001
                pass

    # ---------------------------------------------------------------- decide (fresh from the database)
    allr, seen, dup_in_run = [], set(), 0
    for l in locs:
        for r in scraped[l["location_id"]]["results"]:
            r["_loc"] = l["location_id"]
            if r["google_place_key"] in seen:
                dup_in_run += 1
                continue
            seen.add(r["google_place_key"])
            allr.append(r)
    keys = [r["google_place_key"] for r in allr]
    existing = {}
    for i in range(0, len(keys), 100):
        part = keys[i:i + 100]
        for b in OA.get_all(db, "/businesses", {"select": "*", "google_place_key": "in.(" + ",".join(
                f'"{k}"' for k in part) + ")", "order": "id"}, "read existing Google rows"):
            b.pop("geog", None)
            existing[b["google_place_key"]] = b
    country_locs = OA.get_all(db, "/locations", {"select": "id,state,city,postcode,latitude,longitude",
                                                 "country": f"eq.{CTRY['code']}", "order": "id"},
                              f"read {CTRY['code']} locations")
    locator = OA.Locator(country_locs)
    matcher = Matcher(db, CTRY["code"])
    matcher.add_run_results([r for r in allr if r["google_place_key"] not in existing])
    decisions = []
    for r in allr:
        gv = google_values(r, locator)
        old = existing.get(r["google_place_key"])
        if old:
            if old.get("merged_into_id"):
                old = MA.row(db, old["merged_into_id"])
            patch, conf = update_patch(old, gv)
            decisions.append({"decision": "update" if patch else "unchanged", "r": r, "gv": gv, "old": old,
                              "patch": patch, "conflicts": conf})
        else:
            dec, p = matcher.match(r)
            decisions.append({"decision": dec, "r": r, "gv": gv, "p": p})

    # ---------------------------------------------------------------- report (dry run and apply)
    cnt = Counter(d["decision"] for d in decisions)
    say("")
    say("=" * 100)
    say(f"DECISIONS ({'dry run' if a.dry_run else 'apply'}) - {len(decisions)} unique Google results "
        f"(+{dup_in_run} found again from another of the 3 locations)")
    say("=" * 100)
    for k in ("update", "unchanged", "enrich", "review", "new"):
        say(f"   {k:9} {cnt[k]:>4}")
    for k in ("update", "unchanged", "enrich", "review", "new"):
        ex = [d for d in decisions if d["decision"] == k][:5]
        if not ex:
            continue
        say(f"\n  {k.upper()} - examples:")
        for d in ex:
            r = d["r"]
            if k in ("update", "unchanged"):
                say(f"    G#{d['old']['id']:<6} {r['name'][:40]:40} {r['distance_km']} km  changes: "
                    f"{sorted(d['patch'].keys()) or '-'}  conflicts: {[c['field'] for c in d['conflicts']] or '-'}")
            elif k in ("enrich", "review"):
                p = d["p"]
                say(f"    {r['name'][:38]:38} <-> O#{p['overture_business_id']:<6} {p['overture_name'][:32]:32} "
                    f"{p['method']} {p['distance_m']} m ({p['reason'][:60]})")
            else:
                say(f"    {r['name'][:45]:45} {r['google_category'][:28]:28} {r['distance_km']} km  "
                    f"phone {r['phone'] or '-'}  site {r['domain'] or '-'}")
    dropped = Counter()
    for l in locs:
        dropped.update(scraped[l["location_id"]]["dropped"])
    n_em = sum(len(d["r"]["crawl"].get("emails") or []) for d in decisions)
    n_so = sum(len(d["r"]["crawl"].get("socials") or []) for d in decisions)
    n_pe = sum(len(people_of(d["r"])) for d in decisions)
    n_pe_drop = sum(len(d["r"]["crawl"].get("people") or []) for d in decisions) - n_pe
    crawl_st = Counter(d["r"]["crawl"]["status"] for d in decisions)
    say("")
    say(f"dropped: {dict(dropped)}")
    say(f"website visits: {dict(crawl_st)}")
    say(f"found on websites: e-mails {n_em} (in {sum(1 for d in decisions if d['r']['crawl'].get('emails'))} businesses), "
        f"social links {n_so}, people {n_pe} (not a person, left out: {n_pe_drop})")
    soc = Counter(s["platform"] for d in decisions for s in (d["r"]["crawl"].get("socials") or []))
    say(f"social links by platform: {dict(soc)}")
    ppl = [(d["r"]["name"], p) for d in decisions for p in people_of(d["r"])]
    for bn, p in ppl[:8]:
        say(f"    person: {p['name'][:30]:30} role {p['role'][:25]:25} at {bn[:30]:30} evidence {p['page_url'][:70]}")
    for l in locs:
        s = scraped[l["location_id"]]
        say(f"time #{l['location_id']} {l['city']}: Google {s['seconds_google']} s, websites {s['seconds_sites']} s, "
            f"listings {s['listings']}, kept {len(s['results'])}")
    n_conf = sum(len(d.get("conflicts") or []) for d in decisions)
    say(f"conflicts on existing rows (existing value kept): {n_conf} "
        f"{dict(Counter(c['field'] for d in decisions for c in (d.get('conflicts') or [])))}")

    if a.dry_run:
        say("\nDRY RUN finished: nothing was written to Supabase.")
        return

    # ---------------------------------------------------------------- apply
    writes = [d for d in decisions if d["decision"] != "unchanged"]
    est = len(writes) * 4 * float(OA.settings(db)["est_mb_per_1000_rows"]) / 1000.0 + 0.5
    if size0 + est > C.SIZE_LIMIT_MB:
        C.stop(f"refused: estimate {size0 + est:.1f} MB would be above {C.SIZE_LIMIT_MB} MB")
    os.makedirs(BACKUP_DIR, exist_ok=True)
    bpath = C.free_name(os.path.join(BACKUP_DIR, f"google_area_backup_{dt.datetime.now():%Y%m%d_%H%M%S}.csv"))
    with open(bpath, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["decision", "table", "id", "row_json"])
        for d in decisions:
            if d["decision"] == "update":
                w.writerow(["update", "businesses", d["old"]["id"], json.dumps(d["old"], ensure_ascii=False, default=str)])
            if d["decision"] == "enrich":
                o = MA.row(db, d["p"]["overture_business_id"])
                d["o"] = o
                w.writerow(["enrich (Overture row)", "businesses", o["id"], json.dumps(o, ensure_ascii=False, default=str)])
                for t in MA.MOVE:
                    for x in OA.get_all(db, f"/{t}", {"select": "*", "business_id": f"eq.{o['id']}", "order": "id"}, t):
                        w.writerow(["enrich (Overture child)", t, x["id"], json.dumps(x, ensure_ascii=False, default=str)])
    say(f"\nbackup written (before any write): {os.path.relpath(bpath, C.ROOT)}")

    if not OA.get_all(db, "/keyword_types", {"select": "code", "code": "eq.KEYWORD"}, "read keyword_types"):
        db.call("POST", "/keyword_types", "insert keyword type", body={"code": "KEYWORD", "name": "Keyword",
                                                                      "position": 0}, prefer="return=minimal")
        say("keyword_types: row 'KEYWORD' added (the table was empty)")
    kw = OA.get_all(db, "/keywords", {"select": "id,text", "text": f"eq.{a.keyword.lower()}", "kind": "eq.KEYWORD",
                                      "order": "id"}, "read keyword")
    if kw:
        kw_id = kw[0]["id"]
    else:
        kw_id = db.call("POST", "/keywords", "insert keyword", body={"text": a.keyword.lower(), "kind": "KEYWORD"},
                        prefer="return=representation").json()[0]["id"]
        say(f"keyword '{a.keyword.lower()}' added to keywords (id {kw_id})")

    out = Counter()
    conflicts_all, touched_locs = [], set()
    for d in decisions:
        r, gv = d["r"], d["gv"]
        if d["decision"] == "unchanged":
            bid = d["old"]["id"]
        elif d["decision"] == "update":
            old = d["old"]
            OA.patch(db, "businesses", {"id": f"eq.{old['id']}"}, dict(d["patch"], last_seen_at=now(),
                     **({"details_at": now()} if any(f in d["patch"] for f in LISTING_FIELDS) else {}),
                     **({"enriched_at": now()} if "enrich_status" in d["patch"] or "emails" in d["patch"] else {})),
                     "update existing Google row")
            bid = old["id"]
            for c in d["conflicts"]:
                conflicts_all.append(dict(c, business_id=bid, name=old["name"]))
            fs = [{"business_id": bid, "field": c["field"], "value": str(c["google_value"]), "source": "google",
                   "source_id": r["google_place_key"], "is_current": False,
                   "note": "conflict: existing value kept (google_area run)"} for c in d["conflicts"]]
            fs += [{"business_id": bid, "field": "email", "value": e, "source": "website_crawl",
                    "source_id": r["website_url"], "is_current": True, "note": "found on the business website"}
                   for e in d["patch"].get("emails", []) if e not in (old.get("emails") or [])]
            if fs:
                db.rpc("loader_upsert_field_sources", "field_sources", {"rows": fs})
            touched_locs.add(old.get("location_id"))
        else:
            row = dict(gv, source="google", google_place_key=r["google_place_key"], details_at=now(),
                       enriched_at=now() if gv["enrich_status"] in ("ok",) else None)
            g = db.call("POST", "/businesses", "insert Google business", body=row,
                        prefer="return=representation").json()[0]
            g.pop("geog", None)
            bid = g["id"]
            fs = []
            if gv["phone"]:
                fs.append({"field": "phone", "value": gv["phone"], "source": "google"})
            if gv["website_url"]:
                fs.append({"field": "website", "value": gv["website_url"], "source": "google"})
            for e in gv["emails"]:
                fs.append({"field": "email", "value": e, "source": "website_crawl"})
            if fs:
                db.rpc("loader_upsert_field_sources", "field_sources", {"rows": [dict(
                    x, business_id=bid, source_id=r["google_place_key"] if x["source"] == "google" else r["website_url"],
                    is_current=True, note="google_area run") for x in fs]})
            if d["decision"] == "enrich":
                p = dict(d["p"])
                mid, moved, cf = MA.do_merge(db, p, g, d["o"], note_extra=" from google_area run")
                conflicts_all += [dict(c, business_id=bid, name=g["name"]) for c in cf]
                d["merge_id"] = mid
            elif d["decision"] == "review":
                p = d["p"]
                db.call("POST", "/business_merges", "insert review item", body={
                    "survivor_id": bid, "merged_id": p["overture_business_id"], "method": p["method"],
                    "score": p["score"], "distance_m": p["distance_m"] if p["distance_m"] != "" else None,
                    "status": "review", "note": f"review (google_area run): {p['reason']}"}, prefer="return=minimal")
            touched_locs.add(gv.get("location_id"))
        out[d["decision"]] += 1
        # socials, people, keyword link (for every result, also unchanged ones: upserts / de-duplicated)
        # where each email was found: one row per email; checked_at = this visit (found_at keeps the first time)
        ev = [dict(x, business_id=bid, source="website_crawl", checked_at=now())
              for x in EE.summarise([e for e in (r["crawl"].get("evidence") or []) if e["email"] in (r["crawl"].get("emails") or [])])]
        if ev and evidence_table():
            db.upsert("email_evidence", ev, "business_id,email", "email_evidence")
            out["email evidence rows"] += len(ev)
        # social links: filtered again here (a cached scrape from before the filter may still hold junk)
        crawl_socials = [s for s in (SF.fix_handle(x) for x in (r["crawl"].get("socials") or [])) if not SF.junk_reason(s)]
        people = people_of(r)
        old_p = []
        if people or any(s["platform"] == "linkedin" and s.get("kind") == "person" for s in crawl_socials):
            old_p = OA.get_all(db, "/people", {"select": "id, name, first_name, last_name, linkedin_url, is_person, duplicate_of",
                                               "business_id": f"eq.{bid}", "order": "id"}, "read people")
        mains = [x for x in old_p if x.get("is_person", True) and not x.get("duplicate_of")]
        new_p = []
        if people:
            have = {x["name"].lower() for x in old_p}

            def copy_of(name):   # P2b: same person already saved under another spelling -> mark the new row as a copy
                return next((x["id"] for x in mains if PN.same_person(name, x["name"])), None)
            for p in people:
                if p["name"].lower() in have:
                    continue
                row = {"business_id": bid, "name": p["name"], "role": p["role"] or "unknown",
                       "role_text": p.get("snippet", "")[:300], "evidence_url": p["page_url"], "source": "website_crawl",
                       "confidence": "medium" if p["role"] and p["role"] != "unknown" else "low",
                       # P2: name parts, job title, seniority, person check (people_names.py; only from the page text)
                       **PN.parse(p["name"], p["role"] or "unknown", p.get("snippet", "")[:300]), "name_parsed_at": now(),
                       "duplicate_of": copy_of(p["name"]), "linkedin_url": None}
                twin = next((x for x in new_p if PN.same_person(p["name"], x["name"])), None)
                if twin is not None:   # the same person twice on this site ("Dr A B" / "Dr A B Dr"): keep one
                    if twin["role"] == "unknown" and row["role"] != "unknown":
                        new_p[new_p.index(twin)] = row
                    continue
                have.add(p["name"].lower())
                new_p.append(row)
        # a LinkedIn /in/ profile of someone named on the site belongs to that person, not to the business
        socials = []
        for s in crawl_socials:
            who = SF.person_link(s, [x for x in new_p if not x["duplicate_of"]] + mains)
            if who is None:
                socials.append(dict(s, business_id=bid))
            elif "id" not in who:                      # a person added in this run
                who["linkedin_url"] = who["linkedin_url"] or s["url"]
            elif not who.get("linkedin_url"):          # a person saved before: only an empty LinkedIn is filled
                OA.patch(db, "people", {"id": f"eq.{who['id']}"}, {"linkedin_url": s["url"]}, "person LinkedIn")
                who["linkedin_url"] = s["url"]
                out["people LinkedIn filled"] += 1
        if socials:
            db.rpc("loader_upsert_social_profiles", "social_profiles", {"rows": socials})
            out["socials sent"] += len(socials)
        if new_p:
            db.call("POST", "/people", "insert people", body=new_p, prefer="return=minimal")
            out["people added"] += len(new_p)
        db.upsert("business_keywords", [{"business_id": bid, "keyword_id": kw_id, "distance_km": r["distance_km"],
                                         "position": r["position"], "match_via": "google_search"}],
                  "business_id,keyword_id", "business_keywords")

    # location_stats: Google done for the searched locations; counts recounted for every touched location
    for lid in {l["location_id"] for l in locs} | {x for x in touched_locs if x}:
        g_n = db.count("businesses", {"location_id": f"eq.{lid}", "source": "in.(google,both)", "merged_into_id": "is.null"})
        m_n = db.count("businesses", {"location_id": f"eq.{lid}", "source": "eq.both", "merged_into_id": "is.null"})
        body = {"location_id": lid, "google_rows": g_n, "matched": m_n}
        if lid in ids:
            body["google_done_at"] = now()
        db.upsert("location_stats", [body], "location_id", "location_stats google")
    # tasks: this keyword is now 'done' at each searched location (+ covered neighbours, + keyword counts)
    task_rows = [{"keyword_id": kw_id, "location_id": l["location_id"], "status": "done", "finished_at": now(),
                  "listings": scraped[l["location_id"]]["listings"],
                  "cover_km": a.radius_km if a.cover_km is None else a.cover_km,
                  "places_new": sum(1 for d in decisions if d["r"].get("_loc") == l["location_id"]
                                    and d["decision"] in ("new", "enrich", "review")),
                  "error_kind": "", "last_error": ""} for l in locs]
    db.upsert("tasks", task_rows, "keyword_id,location_id", "tasks done")
    try:
        cov = db.rpc("engine_mark_covered", "mark covered",
                     {"p_keyword_id": kw_id, "p_km": a.radius_km if a.cover_km is None else a.cover_km})
        stn = db.rpc("engine_refresh_keyword_stats", "keyword stats", {"p_keyword_id": kw_id})
        say(f"tasks: {len(task_rows)} done, {cov} neighbour location(s) covered, keyword stats rows {stn}")
    except SystemExit:
        say("note: engine_keywords_1.sql is not run yet -> covered / keyword stats skipped")
    try:  # our category for the new / enriched Google rows, automatic (category_4.sql): a new Google category
        cat = db.rpc("auto_categorize", "categories", {})  # text gets its own category in the right Main / Sub
        say(f"categories: {cat.get('new_categories', 0)} new, businesses set {cat.get('set_new', 0)}, "
            f"changed {cat.get('changed', 0)}, still empty {cat.get('still_empty', 0)}, skipped {cat.get('skipped_texts', [])}")
    except SystemExit:
        say("note: category_4.sql is not run yet -> categories skipped")
    if conflicts_all:
        cpath = C.free_name(os.path.join(C.REPORTS, "google_area_conflicts.csv"))
        with open(cpath, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=sorted({k for c in conflicts_all for k in c}))
            w.writeheader()
            w.writerows(conflicts_all)
        say(f"conflict list: {os.path.relpath(cpath, C.ROOT)} ({len(conflicts_all)})")
    say(f"written: {dict(out)}")
    say(f"database size: before {size0} MB -> after {C.db_size_mb(db)} MB (limit {C.SIZE_LIMIT_MB} MB)")
    say("\nSTATUS of the searched locations:")
    for l in OA.get_all(db, "/location_status", {"select": "location_id,city,postcode,overture_status,google_status,"
                                                 "overture_rows,google_rows,matched", "location_id": "in.(" +
                                                 ",".join(map(str, ids)) + ")", "order": "location_id"}, "status"):
        say(f"   #{l['location_id']} {l['city']:10} {l['postcode']}  Overture {l['overture_status']:5}  Google "
            f"{l['google_status']:8}  overture_rows {l['overture_rows']:>5}  google_rows {l['google_rows']:>4}  "
            f"matched {l['matched']:>3}")
    say("APPLY finished.")


if __name__ == "__main__":
    main()
