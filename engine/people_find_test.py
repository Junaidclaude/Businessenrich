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
check("card name with a degree badge", LI.card_person(
    {"url": "u", "title": "Sam Porter\n· 2nd", "sub": "Managing Director at Porter", "texts": []}, "x")["name"], "Sam Porter")
check("hidden member: the headline is not taken as a name", LI.card_person(
    {"url": "u", "title": "", "sub": "", "texts": ["LinkedIn Member", "Registered Nurse at Porter Health"]}, "x"), None)
check("a box of headings is not a person", LI.card_person(
    {"url": "u", "title": "", "sub": "", "texts": ["Healthcare Services", "Registered Nurse", "Where they live"]}, "x"), None)
p = LI.card_person({"url": "u", "title": "", "sub": "", "alt": "Sam Porter", "texts": ["Head of Sales at Porter"]}, "x")
check("name from the photo", (p["name"], p["title"]), ("Sam Porter", "Head of Sales"))
check("name from the link label", LI.card_person(
    {"url": "u", "title": "", "label": "View Jo Lee’s profile", "texts": ["Owner at Porter"]}, "x")["name"], "Jo Lee")
check("label name photo", LI.label_name("Sam Porter's profile photo"), "Sam Porter")
check("employees list link", LI.search_url(
    "https://www.linkedin.com/search/results/people/?currentCompany=%5B%22123%22%5D&origin=COMPANY_PAGE_CANNED_SEARCH",
    "owner OR director", 2),
    "https://www.linkedin.com/search/results/people/?currentCompany=%5B%22123%22%5D&origin=COMPANY_PAGE_CANNED_SEARCH"
    "&keywords=owner+OR+director&page=2")
check("employees list link, page 1", LI.search_url("https://www.linkedin.com/search/results/people/?currentCompany=1&page=4"),
      "https://www.linkedin.com/search/results/people/?currentCompany=1")
check("members", [LI.members_of(x) for x in ["1,234", "10K+", "2.5K", "", "abc"]], [1234, 10000, 2500, None, None])
check("summary hidden only", LI.summary([], {"hidden": 16, "no_name": 0, "listed": 0, "leaders_only": True}, 1234,
      {"size": "1K-5K employees", "name": "Porter Health"}, "Porter Health"),
      "0 people with a name · 16 hidden by LinkedIn (LinkedIn Member) · 1,234 on LinkedIn · 1K-5K employees · "
      "employees list (decision makers): 0 · LinkedIn shows names only of people in your network")
check("summary parent page", "LinkedIn page: Health New Zealand" in LI.summary(
      [], {"hidden": 0, "no_name": 0, "listed": None}, None, {"name": "Health New Zealand"}, "Alcohol and Drug Service"), True)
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
# --- Find email, rule taught: the second check ---------------------------------------------------------------------
import people_find as P  # noqa: E402
_c = [{"e": "sapo@porter.example", "p": "f2l2", "s": 50, "t": 1, "a": 1},
      {"e": "sapr@porter.example", "p": "f2l2", "s": 0, "v": 1},
      {"e": "saps@porter.example", "p": "f2l2", "s": 0, "v": 1}]
_no = ("invalid", "rejected", ["mailbox_not_found"])
_n = P.next_step(_c, {"sapo@porter.example": _no})
check("email: taught refused -> the ones next to it", ([c["e"] for c in _n[0]], _n[1]),
      (["sapr@porter.example", "saps@porter.example"], "v"))
check("email: taught accepted -> no second check",
      P.next_step(_c, {"sapo@porter.example": ("verified", "accepted", [])}, True), ([], ""))
check("email: taught not answered -> no second check",
      P.next_step(_c, {"sapo@porter.example": ("unknown", "not_probed", [])}, True), ([], ""))
# the third check: the other combinations, only when every asked address was refused and step3 is on
_c3 = [dict(_c[0], r=1)] + [dict(c, a=1) for c in _c[1:]] + [{"e": "sam.porter@porter.example", "p": "first.last", "s": 0},
                                                            {"e": "sam@porter.example", "p": "first", "s": 0}]
_i3 = {"sapr@porter.example": _no, "saps@porter.example": _no}
check("email: second check refused, step3 off -> done", P.next_step(_c3, _i3), ([], ""))
_n = P.next_step(_c3, _i3, True)
check("email: second check refused, step3 on -> the other combinations", ([c["e"] for c in _n[0]], _n[1]),
      (["sam.porter@porter.example", "sam@porter.example"], "u"))
check("email: one not answered -> no third check",
      P.next_step(_c3, {"sapr@porter.example": _no, "saps@porter.example": ("unknown", "not_probed", [])}, True), ([], ""))
check("email: all asked already -> no third check", P.next_step([dict(c, a=1) for c in _c3], _i3, True), ([], ""))
_c2 = [dict(_c[0], r=1)] + [dict(c, a=1) for c in _c[1:]]
check("email: second check finds one", P.best_email(_c2, {"saps@porter.example": ("verified", "accepted", []),
                                                         "sapr@porter.example": _no}, {})[:3],
      ("saps@porter.example", 99, "verified"))
check("email: all refused over two checks", P.best_email(_c2, {"saps@porter.example": _no, "sapr@porter.example": _no}, {})[2],
      "not_found")
check("email: the refused taught one is no guess, the silent ones are no answer",
      P.best_email(_c2, {"saps@porter.example": ("unknown", "not_probed", []), "sapr@porter.example": _no}, {})[:3],
      ("", 0, "no_answer"))

# learning (Settings > Learning): a guess's own pattern, never a variant of a company format
check("learn: a guess's pattern", P.learned_pattern([{"e": "sam.porter@porter.example", "p": "first.last"}], "sam.porter@porter.example"),
      "first.last")
check("learn: never a variant", P.learned_pattern(_c, "saps@porter.example"), "")
check("learn: not in the list", P.learned_pattern(_c, "x@porter.example"), "")
check("learn: a middle-name / birth format", P.learned_pattern([{"e": "sam.l.porter85@porter.example", "p": "first.m.last{yy}"}],
                                                             "sam.l.porter85@porter.example"), "first.m.last{yy}")

print("ALL TESTS PASSED" if not bad else f"{bad} FAILED")
