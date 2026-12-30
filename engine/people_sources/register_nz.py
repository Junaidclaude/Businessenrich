"""People source: New Zealand Companies Office (a company's current directors), through the NZBN API.

Free key: https://portal.api.business.govt.nz/ (sign up, subscribe to the NZBN API, copy the subscription key),
then in engine/.env:  NZBN_API_KEY=...
(NZBN_API_BASE can change the address; default the v5 production gateway.)
The NZBN found is kept in businesses.register_ids.nz.

The exact field names of the NZBN entity answer are read flexibly (roles / directors, rolePerson / firstName /
lastName). Run  python people_find.py --probe register_nz COMPANY_ID  once the key is in, to see the real answer
and confirm the directors come out right.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from people_sources import Stop, best_match, first_last, person, result

KEY = "register_nz"
LABEL = "NZ Companies Office (directors)"
RUNS_ON = "server"
COUNTRY = "NZ"
NEEDS = ["NZBN_API_KEY"]

DEFAULT_BASE = "https://api.business.govt.nz/gateway/nzbn/v5"


def get(path, ctx):
    base = (ctx["env"].get("NZBN_API_BASE") or os.environ.get("NZBN_API_BASE") or DEFAULT_BASE).rstrip("/")
    req = urllib.request.Request(base + path, headers={"Ocp-Apim-Subscription-Key": ctx["env"]["NZBN_API_KEY"],
                                                       "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Stop(f"NZBN API refused the key ({e.code}): check NZBN_API_KEY in engine/.env", fatal=True)
        if e.code == 429:
            raise Stop("NZBN API rate limit: the job goes on at the next run")
        if e.code == 404:
            return {}
        raise


def _name_of_role(r):
    p = r.get("rolePerson") or r.get("person") or {}
    if isinstance(p, dict) and (p.get("lastName") or p.get("firstName")):
        return " ".join(x for x in [p.get("firstName", ""), p.get("middleNames", ""), p.get("lastName", "")] if x)
    for k in ("fullName", "name", "roleName"):
        if isinstance(r.get(k), str) and r[k].strip():
            return r[k]
    return ""


def directors_of(entity):
    """current directors from an NZBN entity answer (field names read flexibly)"""
    roles = entity.get("roles") or entity.get("directors") or []
    out, nzbn = [], entity.get("nzbn", "")
    for r in roles if isinstance(roles, list) else []:
        if not isinstance(r, dict):
            continue
        kind = str(r.get("roleType") or r.get("type") or "Director")
        status = str(r.get("roleStatus") or r.get("status") or "ACTIVE").upper()
        if "director" not in kind.lower() or status not in ("ACTIVE", "CURRENT", "REGISTERED"):
            continue
        name = _name_of_role(r)
        if name:
            out.append(person(first_last(name), "Director", confidence="high",
                              evidence_url=f"https://www.nzbn.govt.nz/mynzbn/nzbndetails/{nzbn}/" if nzbn else "",
                              role_text=f"NZ Companies Office {nzbn}: Director"))
    return out


def find(company, ctx):
    nzbn = (company.get("register_ids") or {}).get("nz", "")
    score = 1.0
    if not nzbn:
        q = urllib.parse.quote(company.get("name", ""))
        items = get(f"/entities?search-term={q}&page-size=10", ctx).get("items") or []
        current = [i for i in items if str(i.get("entityStatusCode", "50")) in ("50", "")
                   or str(i.get("entityStatusDescription", "")).lower() == "registered"]
        match, score = best_match(company, current, lambda i: i.get("entityName", ""))
        if not match:
            return result(detail=f"not found in the NZ register (best name match {score:.2f})")
        nzbn = str(match.get("nzbn", ""))
    entity = get(f"/entities/{nzbn}", ctx)
    people = directors_of(entity)
    return result(people, detail=f"NZBN {nzbn} (name match {score:.2f}): {len(people)} director(s)",
                  company={"register_ids": {"nz": nzbn}})
