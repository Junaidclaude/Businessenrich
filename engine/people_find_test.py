"""Tests for engine/people_sources (no network, no database). Run: python people_find_test.py"""
import common as C
from people_sources import best_match, first_last, load, name_similarity, norm_company
from people_sources import linkedin as LI
from people_sources import register_au_abn as AU
from people_sources import register_nz as NZ
from people_sources import register_uk as UK
from people_sources import website as W

bad = 0


def check(name, got, want):
    global bad
    ok = got == want
    bad += not ok
    print(("ok   " if ok else "BAD  ") + name + ("" if ok else f"   got {got!r} want {want!r}"))


C.utf8_console()
# names in registers
check("flip SMITH, John Peter", first_last("SMITH, John Peter"), "John Peter Smith")
check("flip all caps", first_last("PORTER, SAM"), "Sam Porter")
check("caps O'BRIEN-JONES", first_last("O'BRIEN-JONES, MARY"), "Mary O'Brien-Jones")
check("caps MCDONALD", first_last("MCDONALD, ANNA"), "Anna McDonald")
check("normal name kept", first_last("Sam Porter"), "Sam Porter")
# company matching
check("norm Pty Ltd", norm_company("Porter & Sons Pty. Ltd."), "porter sons")
check("same company", name_similarity("Porter Plumbing Pty Ltd", "PORTER PLUMBING LIMITED"), 1.0)
check("other company", name_similarity("Porter Plumbing", "Harbour Dental") < 0.6, True)
m, s = best_match({"name": "Porter Plumbing", "postcode": "2000"},
                  [{"n": "Porter Plumbing Services", "pc": "3000"}, {"n": "PORTER PLUMBING PTY LTD", "pc": "2000"}],
                  lambda c: c["n"], lambda c: c["pc"])
check("best match + postcode", m and m["n"], "PORTER PLUMBING PTY LTD")
m, s = best_match({"name": "Porter Plumbing"}, [{"n": "Harbour Dental"}], lambda c: c["n"])
check("no match below threshold", m, None)
# LinkedIn cards
check("company page", LI.company_page("https://au.linkedin.com/company/porter-plumbing/about/?x=1"),
      "https://www.linkedin.com/company/porter-plumbing/")
check("company page id", LI.company_page("https://www.linkedin.com/company/135287414/admin/dashboard"),
      "https://www.linkedin.com/company/135287414/")
check("not a company page", LI.company_page("https://www.linkedin.com/in/sam-porter"), "")
check("title from headline", LI.title_of("Managing Director at Porter Plumbing | Growth"), "Managing Director")
check("title with @", LI.title_of("Founder @ Porter"), "Founder")
check("clean name CPA", LI.clean_name("Sam Porter, CPA"), "Sam Porter")
check("clean name pronouns", LI.clean_name("Sam Porter (He/Him)"), "Sam Porter")
check("hidden member", LI.clean_name("LinkedIn Member"), "")
card = {"url": "https://www.linkedin.com/in/sam-porter", "title": "Sam Porter", "sub": "Operations Manager at Porter",
        "texts": []}
p = LI.card_person(card, "https://www.linkedin.com/company/porter/people/")
check("card with classes", (p["name"], p["title"], p["linkedin_url"]),
      ("Sam Porter", "Operations Manager", "https://www.linkedin.com/in/sam-porter"))
card = {"url": "https://www.linkedin.com/in/jo-lee", "title": "", "sub": "",
        "texts": ["Jo Lee", "· 2nd", "Head of Sales at Porter", "Connect"]}
p = LI.card_person(card, "x")
check("card from texts only", (p["name"], p["title"]), ("Jo Lee", "Head of Sales"))
check("card hidden member", LI.card_person({"url": "u", "title": "LinkedIn Member", "sub": "Engineer", "texts": []}, "x"),
      None)
# Australian Business Register
own = AU.owner_of({"Abn": "51824753556", "EntityName": "PORTER, SAMUEL JAMES", "EntityTypeCode": "IND",
                   "EntityTypeName": "Individual/Sole Trader"})
check("ABN sole trader owner", (own["name"], own["title"], own["confidence"]),
      ("Samuel James Porter", "Owner (sole trader)", "high"))
check("ABN company: nobody", AU.owner_of({"EntityTypeCode": "PRV", "EntityName": "PORTER PTY LTD"}), None)
# UK Companies House
officers = UK.officers_of({"items": [
    {"name": "PORTER, Samuel James", "officer_role": "director", "appointed_on": "2019-01-01"},
    {"name": "OLD, Person", "officer_role": "director", "resigned_on": "2020-01-01"},
    {"name": "ACME SECRETARIES LTD", "officer_role": "corporate-secretary"},
    {"name": "LEE, Jo", "officer_role": "secretary"}]}, "01234567")
check("UK current officers", [(o["name"], o["title"]) for o in officers],
      [("Samuel James Porter", "Director"), ("Jo Lee", "Company Secretary")])
# NZ Companies Office (field names read flexibly)
dirs = NZ.directors_of({"nzbn": "9429000000000", "roles": [
    {"roleType": "Director", "roleStatus": "ACTIVE", "rolePerson": {"firstName": "Sam", "lastName": "PORTER"}},
    {"roleType": "Director", "roleStatus": "INACTIVE", "rolePerson": {"firstName": "Old", "lastName": "Person"}},
    {"roleType": "Shareholder", "roleStatus": "ACTIVE", "rolePerson": {"firstName": "Jo", "lastName": "Lee"}}]})
check("NZ active directors", [d["name"] for d in dirs], ["Sam Porter"])
# website helpers
check("website title from snippet", W.title_of({"name": "Sam Porter", "role": "unknown",
                                                "snippet": "Sam Porter - Managing Director"}), "Managing Director")
check("website keeps extractor role", W.title_of({"name": "x", "role": "Psychologist", "snippet": ""}), "Psychologist")
check("website person", W.looks_like_person("Sam Porter"), True)
check("website heading not person", W.looks_like_person("Our Team"), False)
check("website company not person", W.looks_like_person("Porter Plumbing Pty Ltd"), False)
# every source loads and says what it needs
for key in ["website", "linkedin", "register_nz", "register_au_abn", "register_uk"]:
    m = load(key)
    check(f"source {key} complete", all(hasattr(m, a) for a in ("KEY", "LABEL", "RUNS_ON", "COUNTRY", "NEEDS", "find"))
          and m.KEY == key, True)
print("ALL TESTS PASSED" if not bad else f"{bad} FAILED")
