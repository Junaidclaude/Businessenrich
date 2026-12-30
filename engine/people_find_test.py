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
# Find email: the best address of a person (people_find.best_email)
from people_find import best_email  # noqa: E402

D = "@porter.example"
A, B, X, Y, Z = "sam.porter" + D, "sam" + D, "sporter" + D, "samporter" + D, "porter" + D
NOT_FOUND = ("invalid", "rejected", ["mailbox_not_found"])
CATCH = ("risky", "catch_all", ["accept_all"])
NO_ANS = ("unknown", "no_connect", ["smtp_no_connect"])
two = [{"e": A, "p": "first.last", "s": 62, "a": 1}, {"e": B, "p": "first", "s": 20, "a": 1}]
check("email: worked mark wins", best_email(two, {A: CATCH, B: CATCH}, {B: "worked"})[:3], (B, 100, "worked"))
check("email: verified", best_email(two, {A: NOT_FOUND, B: ("verified", "accepted", [])}, {})[:3], (B, 99, "verified"))
prof = [{"e": A, "p": "first.last", "s": 90, "via": "gravatar", "a": 1}, {"e": B, "p": "first", "s": 30}]
check("email: public profile", best_email(prof, {A: CATCH}, {})[:3], (A, 90, "profile"))
check("email: refused profile -> not found", best_email(prof, {A: NOT_FOUND}, {})[:3], ("", 0, "not_found"))
check("email: accept-all -> best guess", best_email(two, {A: CATCH, B: CATCH}, {})[:3], (A, 62, "accept_all"))
check("email: bounced is skipped (its share goes to the rest)", best_email(two, {A: CATCH, B: CATCH}, {A: "bounced"})[:3], (B, 50, "accept_all"))
known = [{"e": A, "p": "first.last", "s": 45}, {"e": B, "p": "first", "s": 60}]
check("email: accept-all seen before (not asked)", best_email(known, {}, {}, asked=False)[:3], (B, 60, "accept_all"))
check("email: all refused", best_email(two, {A: NOT_FOUND, B: NOT_FOUND}, {})[:3], ("", 0, "not_found"))
check("email: no answer -> best guess", best_email(two, {A: NO_ANS, B: NO_ANS}, {})[:3], (A, 62, "no_answer"))
check("email: not answered yet -> best guess", best_email(two, {}, {})[:3], (A, 62, "no_answer"))
top = [{"e": e, "p": "", "s": s, **({"a": 1} if i < 3 else {})} for i, (e, s) in enumerate([(A, 70), (B, 10), (X, 8), (Y, 5), (Z, 3)])]
res = best_email(top, {A: NOT_FOUND, B: NOT_FOUND, X: NOT_FOUND}, {})
check("email: the 3 asked refused -> not found", res[:3], ("", 0, "not_found"))
check("email: says how many were not asked", "2 not asked" in res[3], True)
# the open guesses share the chance of the refused ones (13 asked: 9 refused, 4 no clear answer)
pri = [26, 21, 7, 6, 6, 5, 4, 3, 3, 2, 1, 0, 0]
open_ = {0, 1, 5, 12}
c13 = [{"e": f"g{i}{D}", "p": "", "s": s, "a": 1} for i, s in enumerate(pri)]
it13 = {c["e"]: (NO_ANS if i in open_ else NOT_FOUND) for i, c in enumerate(c13)}
check("email: 9 of 13 refused -> the open ones go up", best_email(c13, it13, {})[:3], (f"g0{D}", 42, "no_answer"))
tp = [{"e": A, "p": "first.last", "s": 70, "a": 1, "t": 1}, {"e": B, "p": "first", "s": 10, "a": 1},
      {"e": X, "p": "flast", "s": 8, "a": 1}]
check("email: the domain's pattern keeps its chance", best_email(tp, {A: NO_ANS, B: NO_ANS, X: NOT_FOUND}, {})[:3], (A, 70, "no_answer"))
check("email: the domain's pattern refused -> the rest share 85", best_email(tp, {A: NOT_FOUND, B: NO_ANS, X: NO_ANS}, {})[:3], (B, 47, "no_answer"))
print("ALL TESTS PASSED" if not bad else f"{bad} FAILED")
