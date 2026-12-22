"""
merge_dryrun.py - Phase B DRY RUN: which Google rows would merge with which Overture rows. WRITES NOTHING to
Supabase. It writes two new report files (never overwrites: _2, _3 ...):
    data/reports/merge_dryrun.csv   every proposed match (auto + review)
    data/reports/merge_review.csv   only the REVIEW items (never merged automatically)

    python engine/merge_dryrun.py

Google side = businesses with source = 'google' in the database (imported by import_google_file.py).
Overture side = businesses with source = 'overture' that are not merged away.
Scope: only Google rows whose location is "Overture done" (elsewhere Overture is not loaded, so "no match" means nothing).

Rules (approved, Phase B v2):
  order    1. phone  2. unique domain  3. name.   One Overture row can be claimed only once (a 2nd claim = review).
  phone    E.164, UNIQUE on both sides. Toll-free / shared numbers (AU 13xx/1300/1800, NZ 0800/0508, US 8xx) are
           never matched. auto only if the two points are <= 500 m apart, otherwise review.
  domain   used by exactly ONE Google row and ONE Overture row; social / directory domains never used.
           auto only if <= 500 m, otherwise review.
  name     auto   : score >= 0.90 AND distance <= 50 m AND >= 2 shared words
           review : score >= 0.70 AND distance <= 150 m AND >= 2 shared words
           else   : no match
  "shared words" = words both names have after removing filler words (pty, ltd, the, clinic, centre ...).
Why 500 m for phone / domain: a unique local number or own website is already strong evidence; Google's pin and
Overture's point for the same office are often 50-300 m apart (building vs street address, big sites like hospitals),
while a different branch with the same number/site is normally kilometres away.
"""

import csv
import os
import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

import common as C
import overture_area as OA
import overture_collector as OC

PHONE_DOMAIN_AUTO_M = 500.0
NAME_AUTO = dict(score=0.90, dist=50.0, words=2)
NAME_REVIEW = dict(score=0.70, dist=150.0, words=2)
STOP = {"pty", "ltd", "limited", "the", "and", "co", "inc", "llc", "services", "service", "clinic", "centre",
        "center", "group", "au", "nz", "of", "at", "dr", "a", "for", "in", "on", "to", "by"}


# ---------------------------------------------------------------------------------------------- normalising
def e164(raw, country):
    """phone text -> (E.164, '') or ('', why) for toll-free / shared / incomplete numbers (never matched)."""
    s = str(raw or "").strip()
    if not s:
        return "", ""
    d = re.sub(r"\D", "", s)
    cc = {"AU": "61", "NZ": "64", "US": "1"}.get(country, "61")
    if s.startswith("+"):
        num = d
    elif d.startswith("00"):
        num = d[2:]
    elif d.startswith(cc) and len(d) > 9:
        num = d
    elif d.startswith("0"):
        num = cc + d[1:]
    elif country == "AU" and (len(d) == 6 and d.startswith("13") or len(d) == 10 and d[:4] in ("1300", "1800")):
        return "", "toll-free / shared (13xx, 1300, 1800)"
    else:
        num = cc + d
    local = num[len(cc):] if num.startswith(cc) else num
    if cc == "61" and (local.startswith("13") or local.startswith("1800") or local.startswith("1300")):
        return "", "toll-free / shared (13xx, 1300, 1800)"
    if cc == "64" and (local.startswith("800") or local.startswith("508")):
        return "", "toll-free (0800 / 0508)"
    if cc == "1" and local[:3] in ("800", "833", "844", "855", "866", "877", "888"):
        return "", "toll-free (US 8xx)"
    if not 8 <= len(num) <= 15:
        return "", "not a full number"
    return "+" + num, ""


def words(s):
    s = re.sub(r"[^a-z0-9 ]+", " ", str(s or "").lower().replace("&", " and "))
    return [t for t in s.split() if t not in STOP]


def name_score(a, b):
    """(score 0..1, number of shared words)"""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0, 0
    ta, tb = set(wa), set(wb)
    shared = len(ta & tb)
    na, nb = " ".join(wa), " ".join(wb)
    if na == nb:
        return 1.0, shared
    jac = shared / len(ta | tb)
    contain = 0.9 if (ta <= tb or tb <= ta) and min(len(ta), len(tb)) >= 2 else 0.0
    return round(max(SequenceMatcher(None, na, nb).ratio(), jac, contain), 3), shared


def meters(lat1, lng1, lat2, lng2):
    if None in (lat1, lng1, lat2, lng2):
        return None
    return OA.km_fast(lat1, lng1, lat2, lng2) * 1000.0


# ---------------------------------------------------------------------------------------------- the matching
def compute(db, country="AU", say=C.say):
    """Returns (proposals, stats, info). Used by this dry run AND by merge_apply.py (same rules, same code)."""
    locs = OA.get_all(db, "/location_status", {"select": "location_id,overture_release", "country": f"eq.{country}",
                                               "order": "location_id"}, "read location status")
    done = {l["location_id"] for l in locs if l["overture_release"]}
    g_all = OA.get_all(db, "/businesses", {
        "select": "id,google_place_key,name,phone,phone_e164,domain,latitude,longitude,state,location_id",
        "source": "eq.google", "merged_into_id": "is.null", "country": f"eq.{country}", "order": "id"},
        "read Google businesses")
    g = [r for r in g_all if r["location_id"] in done]
    ov = OA.get_all(db, "/businesses", {
        "select": "id,overture_id,name,phone,phone_e164,other_phones,domain,latitude,longitude,state,country",
        "source": "eq.overture", "merged_into_id": "is.null", "country": f"eq.{country}", "order": "id"},
        f"read {country} Overture businesses")
    say(f"Google businesses ({country}) in the database: {len(g_all):,}; in scope (location is Overture done): {len(g):,}")
    say(f"Overture businesses ({country}) not merged: {len(ov):,}")

    excl_g, excl_o = Counter(), Counter()
    for r in g:
        r["e164"], why = e164(r["phone_e164"] or r["phone"], country)
        if why:
            excl_g[why] += 1
    g_phone = Counter(r["e164"] for r in g if r["e164"])
    g_dom = Counter(r["domain"] for r in g if r["domain"] and not OC.is_excluded(r["domain"]))
    o_phone, o_dom, grid = defaultdict(set), defaultdict(set), defaultdict(list)
    for o in ov:
        nums = set(o["other_phones"] or [])
        if o["phone_e164"]:
            nums.add(o["phone_e164"])
        elif o["phone"]:
            nums.add(o["phone"])
        for n in nums:
            n2, why = e164(n, o["country"])
            if n2:
                o_phone[n2].add(o["id"])
            else:
                excl_o[why] += 1
        if o["domain"] and not OC.is_excluded(o["domain"]):
            o_dom[o["domain"]].add(o["id"])
        if o["latitude"] is not None:
            grid[(int(o["latitude"] * 1000), int(o["longitude"] * 1000))].append(o)
    by_id = {o["id"]: o for o in ov}

    proposals, used, stats = [], {}, Counter()

    def propose(r, o, method, score, shared, d, status, why):
        if o["id"] in used:
            status, why = "review", why + f"; Overture row already claimed by Google #{used[o['id']]}"
        else:
            used[o["id"]] = r["id"]
        proposals.append({"method": method, "status": status, "score": score, "shared_words": shared,
                          "distance_m": round(d) if d is not None else "", "reason": why,
                          "google_id": r["id"], "google_name": r["name"], "google_phone": r["phone"],
                          "google_domain": r["domain"], "overture_business_id": o["id"],
                          "overture_name": o["name"], "overture_phone": o["phone"], "overture_domain": o["domain"],
                          "state": r["state"]})
        stats[(method, status)] += 1

    for r in g:
        # 1. phone, unique on both sides
        if r["e164"]:
            cands = o_phone.get(r["e164"], set())
            if len(cands) == 1 and g_phone[r["e164"]] == 1:
                o = by_id[next(iter(cands))]
                d = meters(r["latitude"], r["longitude"], o["latitude"], o["longitude"])
                ok = d is not None and d <= PHONE_DOMAIN_AUTO_M
                propose(r, o, "phone", 1.0, name_score(r["name"], o["name"])[1], d, "auto" if ok else "review",
                        "same phone, unique on both sides" + ("" if ok else
                        f"; {'no coordinates' if d is None else f'{d:.0f} m apart (> 500 m)'}"))
                continue
            if cands:
                stats["phone shared (skipped)"] += 1
        # 2. unique domain
        if r["domain"] and not OC.is_excluded(r["domain"]):
            cands = o_dom.get(r["domain"], set())
            if len(cands) == 1 and g_dom[r["domain"]] == 1:
                o = by_id[next(iter(cands))]
                d = meters(r["latitude"], r["longitude"], o["latitude"], o["longitude"])
                ok = d is not None and d <= PHONE_DOMAIN_AUTO_M
                propose(r, o, "domain", 1.0, name_score(r["name"], o["name"])[1], d, "auto" if ok else "review",
                        "same website domain, unique on both sides" + ("" if ok else
                        f"; {'no coordinates' if d is None else f'{d:.0f} m apart (> 500 m)'}"))
                continue
            if cands:
                stats["domain shared (skipped)"] += 1
        # 3. name (best candidate within 150 m)
        if r["latitude"] is not None:
            ci, cj = int(r["latitude"] * 1000), int(r["longitude"] * 1000)
            best = None
            for i in range(ci - 2, ci + 3):
                for j in range(cj - 2, cj + 3):
                    for o in grid.get((i, j), []):
                        d = meters(r["latitude"], r["longitude"], o["latitude"], o["longitude"])
                        if d is None or d > NAME_REVIEW["dist"]:
                            continue
                        s, sh = name_score(r["name"], o["name"])
                        if sh < NAME_REVIEW["words"] or s < NAME_REVIEW["score"]:
                            continue
                        if best is None or (s, -d) > (best[1], -best[3]):
                            best = (o, s, sh, d)
            if best:
                o, s, sh, d = best
                auto = s >= NAME_AUTO["score"] and d <= NAME_AUTO["dist"] and sh >= NAME_AUTO["words"]
                propose(r, o, "name_geo", s, sh, d, "auto" if auto else "review",
                        f"name score {s}, {sh} shared words, {d:.0f} m")
                continue
        stats["no match"] += 1

    info = {"google_total": len(g_all), "google_scope": len(g), "overture": len(ov),
            "excl_g": dict(excl_g), "excl_o": dict(excl_o)}
    return proposals, stats, info


# ---------------------------------------------------------------------------------------------- main
def main():
    C.utf8_console()
    C.say("MODE: DRY RUN (reads Supabase; writes NOTHING to Supabase)")
    db = C.connect()
    proposals, stats, info = compute(db)

    os.makedirs(C.REPORTS, exist_ok=True)
    cols = list(proposals[0].keys()) if proposals else ["method", "status"]
    out_all = C.free_name(os.path.join(C.REPORTS, "merge_dryrun.csv"))
    with open(out_all, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for p in sorted(proposals, key=lambda p: (p["status"], p["method"], -p["score"])):
            w.writerow(p)
    review = [p for p in proposals if p["status"] == "review"]
    rcols = ["method", "score", "shared_words", "distance_m", "google_name", "overture_name", "reason",
             "google_id", "overture_business_id", "google_phone", "overture_phone", "google_domain",
             "overture_domain", "state"]
    out_rev = C.free_name(os.path.join(C.REPORTS, "merge_review.csv"))
    with open(out_rev, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=rcols, extrasaction="ignore")
        w.writeheader()
        for p in sorted(review, key=lambda p: (p["method"], -p["score"])):
            w.writerow(p)

    C.say("")
    C.say("=" * 100)
    C.say("MERGE DRY RUN (strict rules v2) - nothing merged, nothing written to Supabase")
    C.say("=" * 100)
    C.say(f"Google businesses in scope: {info['google_scope']:,}")
    C.say(f"   {'method':9} {'auto':>6} {'review':>7}")
    for m in ("phone", "domain", "name_geo"):
        C.say(f"   {m:9} {stats[(m, 'auto')]:>6} {stats[(m, 'review')]:>7}")
    ta = sum(v for k, v in stats.items() if isinstance(k, tuple) and k[1] == "auto")
    tr = sum(v for k, v in stats.items() if isinstance(k, tuple) and k[1] == "review")
    C.say(f"   {'TOTAL':9} {ta:>6} {tr:>7}")
    C.say(f"   no match (stays a Google-only business): {stats['no match']:,}")
    C.say(f"   phone shared (skipped) {stats['phone shared (skipped)']}, domain shared (skipped) "
          f"{stats['domain shared (skipped)']} (these rows then tried the next method)")
    C.say(f"Google phones never matched: {info['excl_g']}")
    C.say(f"Overture phones never matched: {info['excl_o']}")
    for m in ("phone", "domain", "name_geo"):
        sample = [p for p in proposals if p["method"] == m and p["status"] == "auto"][:15]
        if sample:
            C.say(f"\n  {m} / AUTO - {len(sample)} examples:")
            for p in sample:
                C.say(f"    G#{p['google_id']:<6} {p['google_name'][:36]:36} <-> O#{p['overture_business_id']:<6} "
                      f"{p['overture_name'][:36]:36} {p['distance_m']:>4} m  score {p['score']}")
    C.say("")
    C.say(f"all proposals: {os.path.relpath(out_all, C.ROOT)} ({len(proposals):,})")
    C.say(f"review list  : {os.path.relpath(out_rev, C.ROOT)} ({len(review):,}) - never merged automatically")
    C.say("DRY RUN finished: nothing merged, nothing written to Supabase.")


if __name__ == "__main__":
    main()
