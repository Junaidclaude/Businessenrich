"""People source: Australian Business Register (ABN Lookup).

What it can give: for a SOLE TRADER the ABN's entity name is the owner's own name ("SMITH, JOHN" -> John Smith,
owner). For companies, trusts and partnerships the register lists no people (a company's directors are only in a
paid ASIC extract), so those companies get "no people in the register".
Free GUID: https://abr.business.gov.au/Tools/WebServices (register; the GUID comes by email), then in engine/.env:
ABN_LOOKUP_GUID=...
The ABN found is kept in businesses.register_ids.au_abn (and in businesses.abn when that is empty).
"""
import json
import re
import urllib.parse
import urllib.request

from people_sources import Stop, best_match, first_last, person, result

KEY = "register_au_abn"
LABEL = "Australian Business Register (sole trader owners)"
RUNS_ON = "server"
COUNTRY = "AU"
NEEDS = ["ABN_LOOKUP_GUID"]

BASE = "https://abr.business.gov.au/json"


def get(page, params, guid):
    q = urllib.parse.urlencode({**params, "guid": guid, "callback": "c"})
    with urllib.request.urlopen(f"{BASE}/{page}?{q}", timeout=20) as r:
        text = r.read().decode("utf-8", errors="replace").strip()
    m = re.match(r"^\w+\((.*)\)\s*;?\s*$", text, re.S)          # JSONP: c({...})
    data = json.loads(m.group(1) if m else text)
    msg = (data.get("Message") or "").strip()
    if msg and "guid" in msg.lower():
        raise Stop(f"ABN Lookup refused the GUID: {msg[:120]} (check ABN_LOOKUP_GUID in engine/.env)", fatal=True)
    return data


def owner_of(details):
    """a sole trader's owner from AbnDetails, else None"""
    if details.get("EntityTypeCode") != "IND":
        return None
    abn = details.get("Abn", "")
    return person(first_last(details.get("EntityName", "")), "Owner (sole trader)", confidence="high",
                  evidence_url=f"https://abr.business.gov.au/ABN/View?abn={abn}",
                  role_text=f"ABN {abn}: {details.get('EntityTypeName', 'Individual/Sole Trader')}")


def find(company, ctx):
    guid = ctx["env"]["ABN_LOOKUP_GUID"]
    abn = re.sub(r"\D", "", company.get("abn") or (company.get("register_ids") or {}).get("au_abn", ""))
    score = 1.0
    if len(abn) != 11:
        names = get("MatchingNames.aspx", {"name": company.get("name", ""), "maxResults": 10}, guid).get("Names") or []
        current = [n for n in names if str(n.get("IsCurrent", True)).lower() != "false"]
        match, score = best_match(company, current, lambda n: n.get("Name", ""), lambda n: n.get("Postcode", ""))
        if not match:
            return result(detail=f"not found in the ABN register (best name match {score:.2f})")
        abn = re.sub(r"\D", "", match.get("Abn", ""))
    details = get("AbnDetails.aspx", {"abn": abn}, guid)
    update = {"register_ids": {"au_abn": abn}}
    if score >= 0.95 and not company.get("abn"):
        update["abn"] = abn
    owner = owner_of(details)
    if not owner:
        kind = details.get("EntityTypeName") or "not a sole trader"
        return result(detail=f"ABN {abn} ({kind}): the register lists no people for it", company=update)
    return result([owner], detail=f"ABN {abn} (name match {score:.2f}): sole trader", company=update)
