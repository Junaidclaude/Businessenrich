"""People source: UK Companies House (the company's current officers: directors, secretaries, LLP members).

Free API key: https://developer.company-information.service.gov.uk/ (create an application, "REST" key), then in
engine/.env:  UK_COMPANIES_HOUSE_KEY=...
The company is matched by name (+ postcode) the first time; its company number is kept in
businesses.register_ids.uk so later searches go straight to it.
"""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from people_sources import Stop, best_match, first_last, person, result

KEY = "register_uk"
LABEL = "UK Companies House (directors)"
RUNS_ON = "server"
COUNTRY = "UK"
NEEDS = ["UK_COMPANIES_HOUSE_KEY"]

BASE = "https://api.company-information.service.gov.uk"
SITE = "https://find-and-update.company-information.service.gov.uk"
ROLE = {"director": "Director", "secretary": "Company Secretary", "llp-member": "LLP Member",
        "llp-designated-member": "LLP Designated Member", "nominee-director": "Nominee Director"}


def get(path, key):
    req = urllib.request.Request(BASE + path, headers={
        "Authorization": "Basic " + base64.b64encode(f"{key}:".encode()).decode(), "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Stop("Companies House refused the key (401): check UK_COMPANIES_HOUSE_KEY in engine/.env", fatal=True)
        if e.code == 429:
            time.sleep(60)
            raise Stop("Companies House rate limit (600 requests / 5 minutes): the job goes on at the next run")
        if e.code == 404:
            return {}
        raise


def officers_of(data, number):
    out = []
    for o in data.get("items") or []:
        if o.get("resigned_on") or "corporate" in (o.get("officer_role") or ""):
            continue
        role = ROLE.get(o.get("officer_role", ""), (o.get("officer_role") or "").replace("-", " ").title())
        out.append(person(first_last(o.get("name", "")), role, confidence="high",
                          evidence_url=f"{SITE}/company/{number}/officers",
                          role_text=f"Companies House {number}: {role}, appointed {o.get('appointed_on', '?')}"))
    return out


def find(company, ctx):
    key = ctx["env"]["UK_COMPANIES_HOUSE_KEY"]
    number = (company.get("register_ids") or {}).get("uk", "")
    score = 1.0
    if not number:
        q = urllib.parse.quote(company.get("name", ""))
        found = get(f"/search/companies?q={q}&items_per_page=10", key).get("items") or []
        active = [c for c in found if c.get("company_status") in ("active", None)]
        match, score = best_match(company, active, lambda c: c.get("title", ""),
                                  lambda c: (c.get("address") or {}).get("postal_code", "").replace(" ", ""))
        if not match:
            return result(detail=f"not found in Companies House (best name match {score:.2f})")
        number = match["company_number"]
    data = get(f"/company/{number}/officers?items_per_page=100", key)
    people = officers_of(data, number)
    return result(people, detail=f"company {number} (name match {score:.2f}): {len(people)} current officer(s)",
                  company={"register_ids": {"uk": number}})
