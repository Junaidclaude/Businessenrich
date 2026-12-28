"""
Tests for email_rules.py and email_smtp.py (no internet, no database):  python email_rules_test.py
The SMTP test talks to a FAKE mail server on this PC (127.0.0.1), never to a real one.
"""
import datetime as dt
import socketserver
import threading
import time

import email_rules as R
import email_smtp as S

OK_DNS = {"status": "ok"}
fails = 0


def check(label, got, want):
    global fails
    good = got == want
    fails += 0 if good else 1
    print(f"  {'ok  ' if good else 'FAIL'} {label}: {got}" + ("" if good else f"   (expected {want})"))


def run(raw, site="", name="", dns=OK_DNS, places=(), people=(), sources=(), smtp=""):
    f = R.analyse(raw, R.site_host(site, ""), name, places, people, sources)
    R.apply_sharing([(f, 1, R.site_host(site, ""), name)])
    return f, R.score(f, dns, smtp)


print("clean + form")
check("trailing dots", R.clean("info@abeltasmancentre.co.nz..")[0], "info@abeltasmancentre.co.nz")
check("backtick", R.clean("`nowrasouth@choicesflooring.com.au")[0], "nowrasouth@choicesflooring.com.au")
check("mailto + %20", R.clean("mailto:%20Info@Shop.com.au?subject=hi")[0], "info@shop.com.au")
check("ampersand is allowed", R.form("p&f@radford.act.edu.au")[2], "")
check("cut TLD -> typo", R.form("themueslibar@hotmail.c")[1:], ("hotmail.com", "typo_domain"))
check("image file", R.form("logo@2x.png")[2], "file_name")
check(".con typo", R.form("info@shop.con")[1:], ("shop.com", "typo_domain"))
check("no @", R.form("info.shop.com")[2], "bad_format")

print("org domain")
check("com.au", R.org_domain("mail.abc.com.au"), "abc.com.au")
check("nsw gov", R.org_domain("mnclhd.health.nsw.gov.au"), "health.nsw.gov.au")
check("co.nz", R.org_domain("www.harcourts.co.nz"), "harcourts.co.nz")
check("Wix page = no own website", R.own_site("https://mybiz.wixsite.com/home", ""), "")
check("own website kept", R.own_site("https://www.mybiz.com.au/contact", ""), "mybiz.com.au")
check("Outlook Safe Link unwrapped", R.own_site("https://aus01.safelinks.protection.outlook.com/?url=https%3A%2F%2Fwww.ljhooker.com.au%2Fgungahlin&data=x", ""), "ljhooker.com.au")
check("government portal = no own website", R.own_site("https://www.nsw.gov.au", ""), "")
check("link-in-bio page = no own website", R.own_site("https://beacons.ai/thelisteningroom", ""), "")
check("fake-mail generator", R.analyse("cindy@jourrapide.com", "shop.com.au", "Shop").hard, "disposable")

print("name match")
check("full name", R.name_match("Smith Plumbing", "smithplumbing"), 2)
check("all generic words, whole name", R.name_match("Nelson Plumbing", "nelsonplumbing"), 2)
check("acronym", R.name_match("Australian National University", "anu"), 2)
check("generic word only", R.name_match("Smith Plumbing", "plumbingpros"), 0)
check("distinctive word = whole name", R.name_match("Causley Psychology", "causleyclinic"), 2)
check("partial", R.name_match("Causley Family Psychology Clinic", "causleyhealth"), 1)
check("accents + apostrophe", R.name_match("L'\u00c9picerie Gourmet", "lepicerie"), 2)
check("short form of a word", R.name_match("Canberra Physiotherapy", "canberraphysio"), 2)
check("short free-mail name = partly", R.name_match("Jax Tyres", "jax", local=True), 1)
check("words + initials", R.name_match("Nelson Women's Centre", "nelsonwc"), 2)
check("initials with 'of'", R.name_match("House of Travel", "hot"), 2)
check("initials + word in the address", R.analyse("uchskaleen.information@ed.act.edu.au", "kaleenhs.act.edu.au",
                                                 "University of Canberra High School Kaleen").name_level, 2)

def m(f):
    """(match_score, business_match) of a company's email: rules v6 keep it apart from the mailbox score"""
    return R.match(f)[:2]


print("scores (rules v6: score = is the mailbox there; the business match is a number of its own)")
check("the tests add up to 100", sum(R.POINTS.values()), 100)
f, r = run("info@smithplumbing.com.au", "https://www.smithplumbing.com.au", "Smith Plumbing", sources=["meta"])
check("own domain + MX = unverified 30 (mailbox not tested), match high", (r[:2], m(f)), (("unverified", 30), (88, "high")))
f, r = run("smithplumbing@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing", sources=["meta"])
check("gmail with business name, only on Facebook: match capped 69 (medium)", (r[:2], m(f), "free_not_on_site" in r[2]),
      (("unverified", 30), (69, "medium"), True))
f, r = run("smithplumbing@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing", sources=["website"])
check("gmail with business name, on its own website = match high", (r[0], m(f)), ("unverified", (82, "high")))
f, r = run("smithplumbing@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing", sources=["website_old"])
check("old Google scraper found it on the website = own website", m(f), (82, "high"))
f = R.analyse("smithplumbing@gmail.com", R.own_site("https://facebook.com/smithplumbing", ""), "Smith Plumbing", sources=["website_old"])
check("'website' is a Facebook page (as the checker sees it): not its own website, match capped", (m(f), f.on_own_site),
      ((69, "medium"), False))
f, r = run("info@smithplumbing.com.au", "https://smithplumbing.com.au", "Smith Plumbing", sources=["meta"])
check("own-domain email from Facebook only: not capped", m(f), (88, "high"))
f, r = run("kd77@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing")
check("gmail without the name: no minus (match 55 medium)", (r[:2], m(f)), (("unverified", 30), (55, "medium")))
f, r = run("example@mysite.com", "https://shop.com.au", "Shop")
check("template address", r, ("invalid", 0, ["placeholder"]))
f, r = run("impallari@gmail.com", "https://shop.com.au", "Shop")
check("font designer", r[2], ["third_party_known"])
f, r = run("noreply@shop.com.au", "https://shop.com.au", "Shop")
check("no-reply = do not contact (suppressed), not invalid", (r, R.do_not_contact(r[0], r[2])), (("suppressed", 0, ["no_reply"]), True))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "nxdomain"})
check("domain does not exist = invalid 0", r, ("invalid", 0, ["domain_not_found"]))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns=None)
check("no DNS yet = unknown 15 (format + spelling + blocklist)", (r[:2], R.main_reason(r[2], r[0])), (("unknown", 15), "dns_not_checked"))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "no_mx"})
check("no MX, only an A record = unverified 25 (5 points, not 10)", (r[:2], R.main_reason(r[2], r[0])), (("unverified", 25), "no_mx"))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "servfail"})
check("server failure, own domain = unknown", (r[0], R.main_reason(r[2], r[0])), ("unknown", "dns_failed"))
f, r = run("info@other.com.au", "https://shop.com.au", "Shop", dns={"status": "servfail"})
check("server failure, other domain = unknown, not invalid", r[0], "unknown")
f, r = run("j.smith@shop.com.au", "https://shop.com.au", "Shop", people=[("john", "smith")])
check("person on the site (last name)", ("named_match" in r[2], f.kind), (True, "personal"))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", smtp="rejected")
check("mailbox rejected", r, ("invalid", 0, ["mailbox_not_found"]))
f, r = run("nowra@shop.com.au", "https://shop.com.au", "Shop Nowra", places=["Nowra"])
check("branch", "branch_match" in r[2], True)

print("website name / other ending / name split over the email (business match)")
f, r = run("info@zambrero.com", "https://www.zambrero.com.au", "Zambrero Belconnen")
check("same name, other ending = same domain", (f.rel, r[0], m(f)), ("match", "unverified", (85, "high")))
f = R.analyse("info@ambulance.vic.gov.au", "ambulance.nsw.gov.au", "Ambulance Station")
check("same name in another state's gov domain = not the same", f.rel, "other")
f, r = run("info_blch@ed.act.edu.au", "http://www.blch.act.edu.au", "Belconnen High School", sources=["meta"])
check("website name in the address", (m(f), "site_name_match" in r[2]), ((80, "high"), True))
f, r = run("mhrt-mhrt@health.nsw.gov.au", "http://www.mhrt.nsw.gov.au", "Mental Health Review Tribunal")
check("website name = not random", (m(f), "random_looking" in r[2]), ((77, "high"), False))
f, r = run("enquiries@stjohn.org.au", "http://www.stjohnact.com.au", "St John Ambulance ACT", sources=["meta"])
check("parent organisation domain", (m(f), "site_name_match" in r[2]), ((80, "high"), True))
f, r = run("andrew.leigh.mp@aph.gov.au", "", "Andrew Leigh MP", sources=["meta"])
check("name split over the address", (m(f), "name_match" in r[2]), ((80, "high"), True))
f, r = run("christina@tinataylor.com.au", "https://www.christinataylortherapy.com.au", "Christina Taylor Therapy")
check("first name + domain surname", m(f)[1], "high")
f, r = run("tina@tinataylor.com.au", "http://www.enhancingdesire.com.au", "Enhancing Desire Relationship Therapy")
check("unrelated domain = match low; the mailbox score does not change", (r[:2], m(f), "other_domain" in r[2]),
      (("unverified", 30), (45, "low"), True))
f, r = run("kbcafe2019@gmail.com", "https://kbcafe.com.au", "Kingston Beach Cafe", sources=["website"])
check("gmail with the website name (found on the site)", m(f), (82, "high"))
f, r = run("devanaescapecanberra@gmail.com", "http://devanaescape.com.au", "Sui Massage & Day Spa", sources=["meta"])
check("gmail = website name, website not the business", (m(f), f.name_level), ((68, "medium"), 1))
f, r = run("placeholderprofilellm@gmail.com", "https://shop.com.au", "Shop")
check("placeholder word inside", r[2], ["placeholder"])
f, r = run("mymail@mailservice.com", "https://livingwellpsych.com.au", "Living Well Psychology")
check("template 'mymail@'", r[2], ["placeholder"])
f, r = run("xkcdqwrtzp@gmail.com", "https://shop.com.au", "Shop")
check("random gmail = a flag only: unverified 30, no points lost", ("random_looking" in r[2], r[:2], m(f)),
      (True, ("unverified", 30), (55, "medium")))

print("sharing (business match)")
pairs = []
for i in range(5):     # the same designer email on 5 unrelated businesses
    site = f"business{i}.com.au"
    pairs.append((R.analyse("hello@designer.com", site, f"Business{i} Psychology"), i, site, f"Business{i} Psychology"))
for i in range(4):     # a chain: 4 branches, email on their own domain
    pairs.append((R.analyse("info@headspace.org.au", "headspace.org.au", f"headspace Town{i}"), 10 + i,
                  "headspace.org.au", f"headspace Town{i}"))
R.apply_sharing(pairs)
check("designer email on 5 businesses: match 0 low (the mailbox may still exist)",
      (pairs[0][0].share_rule, R.score(pairs[0][0], OK_DNS)[0], m(pairs[0][0])), ("third_party", "unverified", (0, "low")))
check("chain on its own domain", (pairs[6][0].share_rule, m(pairs[6][0])), ("chain", (85, "high")))

pairs = []
for i in range(5):     # the designer's address on 5 client businesses + the designer's own listing
    site = f"client{i}.com.au"
    pairs.append((R.analyse("hello@pixelcraft.com", site, f"Client{i} Dental"), i, site, f"Client{i} Dental"))
pairs.append((R.analyse("hello@pixelcraft.com", "", "Pixelcraft Web Studio"), 9, "", "Pixelcraft Web Studio"))
R.apply_sharing(pairs)
check("owner of a shared address", (pairs[5][0].share_rule, m(pairs[5][0])), ("shared_owner", (77, "high")))
check("its clients", (pairs[0][0].share_rule, m(pairs[0][0])), ("third_party", (0, "low")))
pairs = [(R.analyse("kd77@gmail.com", "smithplumbing.com.au", "Smith Plumbing"), 1, "smithplumbing.com.au", "Smith Plumbing"),
         (R.analyse("kd77@gmail.com", "joneselectrical.com.au", "Jones Electrical"), 2, "joneselectrical.com.au", "Jones Electrical")]
R.apply_sharing(pairs)
check("2 unrelated businesses -10", (pairs[0][0].share_rule, m(pairs[0][0])), ("shared_unrelated", (45, "low")))
pairs = [(R.analyse("sales@axisdigital.com.au", "iphonerepair.com.au", "iPhone Repair Canberra"), 1, "iphonerepair.com.au", "iPhone Repair Canberra"),
         (R.analyse("sales@axisdigital.com.au", "applefix.com.au", "Apple Fix Canberra"), 2, "applefix.com.au", "Apple Fix Canberra")]
R.apply_sharing(pairs)
check("2 listings on a parent domain = match low, not invalid", (pairs[0][0].share_rule, R.score(pairs[0][0], OK_DNS)[0], m(pairs[0][0])),
      ("shared_unrelated", "unverified", (45, "low")))

print("email on its own (typed / uploaded, no business): no business match")
def alone(raw, dns=OK_DNS, smtp=""):
    return R.score(R.analyse(raw, "", ""), dns, smtp, business=False, published=False)
check("domain takes mail = unverified 30 (never verified without the mailbox test)", alone("info@smithplumbing.com.au")[:2], ("unverified", 30))
check("gmail = same, free shown, no minus", (alone("jane.smith@gmail.com")[:2], "free_email" in alone("jane.smith@gmail.com")[2]),
      (("unverified", 30), True))
check("random-looking = a flag, no points lost", (alone("xkcdqwrtzp@gmail.com")[:2], "random_looking" in alone("xkcdqwrtzp@gmail.com")[2]),
      (("unverified", 30), True))
check("no MX record, only an address = unverified 25", alone("info@shop.com.au", {"status": "no_mx"})[:2], ("unverified", 25))
check("server failure = unknown, not invalid", alone("info@shop.com.au", {"status": "servfail"})[0], "unknown")
check("timeout = unknown 15, no DNS points", alone("info@shop.com.au", {"status": "error"})[:2], ("unknown", 15))
check("domain missing = invalid", alone("info@shop.com.au", {"status": "nxdomain"})[2], ["domain_not_found"])
check("typo = invalid + hint", (alone("info@gmail.con")[0], R.analyse("info@gmail.con", "", "").suggestion), ("invalid", "info@gmail.com"))
check("not looked up yet = unknown", alone("info@shop.com.au", None)[0], "unknown")
check("throw-away = invalid", alone("x@mailinator.com")[2], ["disposable"])
check("no business = no business match", R.match(R.analyse("info@shop.com.au", "", ""), business=False), (0, "", []))

print("rules v6: only the mailbox test makes an email verified")
NORMAL = {"status": "ok", "catch_all": "normal"}      # our check found that this domain refuses a made-up address
def box(smtp, dns=OK_DNS, raw="jane@shop.com.au"):
    s = alone(raw, dns, smtp)
    return s[0], s[1], R.main_reason(s[2], s[0], business=False)
check("accepted + a made-up address refused = verified 100", box("accepted", NORMAL), ("verified", 100, "mailbox_ok"))
check("accepted, made-up-address test unclear = verified 90", (box("accepted"), "catch_all_unclear" in alone("jane@shop.com.au", smtp="accepted")[2]),
      (("verified", 90, "mailbox_ok"), True))
check("accept-all server, no sign either way = risky 50, unsure", box("catch_all"), ("risky", 50, "catch_all_unsure"))


def lvl(raw, site="shop.com.au", sources=(), people=()):
    s = R.score(R.analyse(raw, site, "Shop", (), list(people), list(sources)), OK_DNS, "catch_all")
    return s[0], s[1], next((r for r in s[2] if r.startswith("catch_all_")), "")


check("accept-all + role address (info@) = likely good 65", lvl("info@shop.com.au"), ("risky", 65, "catch_all_likely_good"))
check("accept-all + on its own website = likely good 65", lvl("jane@shop.com.au", sources=["website"]),
      ("risky", 65, "catch_all_likely_good"))
check("accept-all + a person's name from that site = likely good", lvl("j.smith@shop.com.au", people=[("john", "smith")])[2],
      "catch_all_likely_good")
check("accept-all + random-looking, not published = likely bad 40", lvl("xk7qz9wpv@shop.com.au"), ("risky", 40, "catch_all_likely_bad"))
check("accept-all + random-looking but on its own website = likely good", lvl("xk7qz9wpv@shop.com.au", sources=["website"])[2],
      "catch_all_likely_good")
check("accept-all + typo-like domain (even info@) = likely bad", lvl("info@smithplumbng.com.au", site="smithplumbing.com.au")[2], "catch_all_likely_bad")
check("accept-all is never verified, whatever the level", {lvl(e)[0] for e in ("info@shop.com.au", "jane@shop.com.au", "xk7qz9wpv@shop.com.au")},
      {"risky"})
check("server answered, no clear yes or no = unknown 40", box("unknown"), ("unknown", 40, "smtp_unknown"))
check("no mail server reached = unknown 30", box("no_connect"), ("unknown", 30, "smtp_no_connect"))
check("our IP blocked by the server = unknown 30, never invalid", box("blocked"), ("unknown", 30, "smtp_ip_blocked"))
check("not probed from this IP = unknown 30, never invalid", box("not_probed"), ("unknown", 30, "smtp_not_probed"))
check("mail server said no = invalid 0", box("rejected"), ("invalid", 0, "mailbox_not_found"))
check("not tested = unverified 30", box(""), ("unverified", 30, "mailbox_not_checked"))
check("random-looking but accepted = verified (random is only a flag)", box("accepted", NORMAL, "xkcdqwrtzp@gmail.com")[:2], ("verified", 100))
check("only an A record + accepted = verified 85", box("accepted", {"status": "no_mx"})[:2], ("verified", 85))
check("near-miss domain + accepted = verified 95 (spelling 0)", box("accepted", NORMAL, "jo@bigpnd.com")[:2], ("verified", 95))
check("accepted never saves a hard fail", box("accepted", raw="x@mailinator.com")[:2], ("invalid", 0))

print("typed / uploaded emails: no 'verified' without the mailbox test")
check("two look-alike gmail addresses: both unverified 30", [alone(e)[:2] for e in ("jo.sample@gmail.com", "jo.sampel@gmail.com")],
      [("unverified", 30), ("unverified", 30)])
check("main reason (typed) = mailbox not checked", R.main_reason(alone("jo.sample@gmail.com")[2], "unverified", business=False), "mailbox_not_checked")
f, r = run("tradie4521@gmail.com", "https://shop.com.au", "Shop")
check("main reason (business, gmail alone) = free email, no minus", (r[0], R.main_reason(r[2], r[0])), ("unverified", "free_email"))
f, r = run("priya@otherfirm.com.au", "https://shop.com.au", "Shop", people=[("priya", "")])
f2, r2 = run("priya@otherfirm.com.au", "https://shop.com.au", "Shop")
check("named match: +15 business match, the mailbox score stays the same", (R.match(f)[0] - R.match(f2)[0], r[1] - r2[1], "named_match" in r[2]),
      (15, 0, True))
check("letters + digits without a vowel = random", [R.looks_random(x) for x in ("xq7zkw9p", "tradie4521", "nswrfs", "b2b4you")],
      [True, False, False, False])
f = R.analyse("info@shop.com.au", "shop.com.au", "Shop")
check("typed with its company: unverified 30, match high", (R.score(f, OK_DNS, published=False)[:2], m(f)), (("unverified", 30), (85, "high")))

print("rules v2: glued text, suggestions only, named match, sources, evidence")
f = R.analyse("name@harbourplumbing.com.auimportant", "", "")
check("glued text = format fail + suggestion, email unchanged", (f.hard, f.suggestion, f.email),
      ("glued_text", "name@harbourplumbing.com.au", "name@harbourplumbing.com.auimportant"))
check("real long ending is not glued text", [R.form(e)[2] for e in ("a@b.community", "a@b.network", "a@b.auto")], ["", "", ""])
f = R.analyse("info@gmial.com", "", "")
check("typo: suggested, never changed", (f.hard, f.suggestion, f.email), ("typo_domain", "info@gmail.com", "info@gmial.com"))
f, r = run("priya@shop.com.au", "https://shop.com.au", "Shop", people=[("priya", "")])
check("first name of a person on the site = named match", "named_match" in r[2], True)
f, r = run("pnaidu88@gmail.com", "https://shop.com.au", "Shop", people=[("priya", "naidu")], sources=["website"])
check("gmail with a person's last name, on the site: +15 -> match 75 high", m(f), (75, "high"))
f, r = run("ann@shop.com.au", "https://shop.com.au", "Shop", people=[("jo", "ng")])
check("2-letter names never match", "named_match" in r[2], False)
f, r = run("hello@gmail.com", "https://shop.com.au", "Shop", sources=["meta", "website_old", "website"])
check("same email in Overture + Google + website = +15", ("all_sources_agree" in r[2], m(f)), (True, (75, "high")))
f, r = run("hello@gmail.com", "https://shop.com.au", "Shop", sources=["foursquare", "website_old"])
check("2 of 3 agree = +10 (website_old is 'found on the website' too, +5)", ("sources_agree" in r[2], m(f)), (True, (70, "high")))
ev = [{"page_url": "https://client.com.au/", "method": "text", "page_type": "footer", "in_footer": True, "credit": True}]
f = R.analyse("studio@pixelweb.com.au", "client.com.au", "Client Cafe", evidence=ev)
check("in 'designed by' text = footer credit, match low", (f.credit, m(f), "footer_credit" in R.score(f, OK_DNS)[2]),
      (True, (5, "low"), True))
ev = [{"page_url": "https://shop.com.au/contact-us", "method": "mailto", "page_type": "contact", "in_footer": False, "credit": False}]
f, r = run("hello@gmail.com", "https://shop.com.au", "Shop")
f2 = R.analyse("hello@gmail.com", "shop.com.au", "Shop", evidence=ev)
check("mailto on the contact page = +5 business match", R.match(f2)[0] - R.match(f)[0], 5)
pairs = [(R.analyse("web@agency.com.au", f"site{i}.com.au", f"Firm{i}",
                    evidence=[{"page_url": f"https://site{i}.com.au/", "method": "text", "page_type": "other",
                               "in_footer": False, "credit": False}]), i, f"site{i}.com.au", f"Firm{i}") for i in range(3)]
R.apply_sharing(pairs)
check("seen on 3 different websites = third party", pairs[0][0].share_rule, "third_party")

print("steps (the website's pass / warning / fail view)")
def st(raw, site="", name="", dns=OK_DNS, business=True, smtp=""):
    reasons = run(raw, site, name, dns, smtp=smtp)[1][2] if business else alone(raw, dns, smtp)[2]
    return R.steps(reasons, business)
check("11 steps, in order", R.STEPS, ("format", "spelling", "blocklist", "domain", "mail_server", "smtp", "mailbox", "catch_all",
                                      "looks_real", "business", "shared"))
s = st("logo@2x.png")
check("file name: format fails, rest not reached", (s["format"], s["spelling"], s["shared"]), ("fail", "skip", "skip"))
s = st("info@gmail.con", business=False)
check("typo: spelling fails after format passed", (s["format"], s["spelling"], s["domain"]), ("pass", "fail", "skip"))
s = st("x@mailinator.com", business=False)
check("throw-away: blocklist fails", (s["spelling"], s["blocklist"], s["domain"]), ("pass", "fail", "skip"))
s = st("example@mysite.com", business=False)
check("template address: blocklist fails", (s["spelling"], s["blocklist"], s["domain"]), ("pass", "fail", "skip"))
s = st("info@shop.com.au", dns={"status": "nxdomain"}, business=False)
check("missing domain: steps 1-3 pass, domain fails", (s["blocklist"], s["domain"], s["mail_server"]), ("pass", "fail", "skip"))
s = st("info@shop.com.au", dns={"status": "null_mx"}, business=False)
check("takes no email: domain passes, mail server fails", (s["domain"], s["mail_server"]), ("pass", "fail"))
s = st("info@shop.com.au", "shop.com.au", "Shop")
check("good business email: all pass, the 3 mailbox steps not tested", (set(s.values()) - {"pass"}, s["smtp"], s["mailbox"], s["catch_all"]),
      ({"off"}, "off", "off", "off"))
s = st("info@shop.com.au", business=False)
check("on its own: business + shared not compared", (s["business"], s["shared"]), ("off", "off"))
s = st("info@shop.com.au", "other.com.au", "Bakery Cafe", dns={"status": "no_mx"})
check("other domain + no MX = warnings", (s["business"], s["mail_server"]), ("warn", "warn"))
s = st("info@shop.com.au", "shop.com.au", "Shop", dns={"status": "servfail"})
check("server failure: domain + mail server unknown, scoring goes on", (s["domain"], s["mail_server"], s["looks_real"]), ("unknown", "unknown", "pass"))
s = st("info@shop.com.au", "shop.com.au", "Shop", dns=None)
check("not looked up yet = wait", (s["domain"], s["mail_server"]), ("wait", "wait"))
check("free mail with the name = business passes", R.steps(["free_name_match", "free_email", "mx_ok"])["business"], "pass")
check("free mail without the name = warning", R.steps(["free_email", "mx_ok"])["business"], "warn")
s = st("name@site.com.auimportant", business=False)
check("glued text: format fails", (s["format"], s["spelling"]), ("fail", "skip"))
check("tally", R.step_tally([(["bad_format"], True), (["domain_match", "mx_ok"], True)])["domain"], {"skip": 1, "pass": 1})
for what, dns, smtp, want in (
        ("verified", NORMAL, "accepted", ("pass", "pass", "pass")),
        ("accepted, made-up-address test unclear", OK_DNS, "accepted", ("pass", "pass", "unknown")),
        ("accept-all server", OK_DNS, "catch_all", ("pass", "warn", "warn")),
        ("no clear answer", OK_DNS, "unknown", ("pass", "unknown", "off")),
        ("no mail server reached", OK_DNS, "no_connect", ("unknown", "unknown", "off")),
        ("our IP blocked", OK_DNS, "blocked", ("unknown", "unknown", "off")),
        ("not probed from this IP", OK_DNS, "not_probed", ("unknown", "unknown", "off")),
        ("mailbox does not exist", OK_DNS, "rejected", ("pass", "fail", "skip")),
        ("not tested", OK_DNS, "", ("off", "off", "off"))):
    s = st("jane@shop.com.au", dns=dns, smtp=smtp, business=False)
    check(f"mailbox steps, {what}: smtp / mailbox / catch_all", (s["smtp"], s["mailbox"], s["catch_all"]), want)

print("evidence: designer credit goes to the right email; one row per email")
import email_evidence as EE  # noqa: E402
for what, html, want in [
        ("own email next to a credit for someone else", '<footer>Site by Inkwell hello@inkwell.com.au x@a.com.au</footer>', ["hello@inkwell.com.au"]),
        ("business gmail, credit after it", '<footer>Email us: joe.plumber@gmail.com | Website by XYZ</footer>', []),
        ("designer right after the words", '<footer>Website designed by Pixel Fox Studio - web@pixelfoxstudio.com.au</footer>', ["web@pixelfoxstudio.com.au"]),
        ("mailto, name in the domain", '<footer>Powered by Pixel Fox Studio <a href="mailto:web@pixelfoxstudio.com.au">mail</a></footer>', ["web@pixelfoxstudio.com.au"]),
        ("business mailto, credit to a platform", '<footer><a href="mailto:info@a.com.au">info@a.com.au</a> Powered by Squarespace</footer>', []),
        ("designer gmail right after the words", '<footer>Site by Sam K designs sam.k.designs@gmail.com</footer>', ["sam.k.designs@gmail.com"])]:
    check(f"credit: {what}", sorted(r["email"] for r in EE.find_evidence("https://a.com.au/", html) if r["credit"]), want)
rows = EE.find_evidence("https://a.com.au/contact", '<main><a href="mailto:x@a.com.au">x@a.com.au</a></main><footer>x@a.com.au</footer>') + \
    EE.find_evidence("https://a.com.au/", "<footer>x@a.com.au</footer>")
one = EE.summarise(rows)
check("summary: one row, best = contact page mailto, every way kept", [(r["page_type"], r["method"], r["methods"], r["page_types"], r["pages"], r["in_footer"]) for r in one],
      [("contact", "mailto", ["mailto", "text"], ["contact", "footer"], 2, False)])
f = R.analyse("x@a.com.au", "a.com.au", "A Co", evidence=one)
check("summary row read back: contact page yes, JSON-LD no", (f.contact_page, f.structured), (True, False))
f = R.analyse("wattlecreekplumbing@gmail.com", "wattlecreekplumbing.com.au", "Wattle Creek Plumbing",
              evidence=[{"page_url": "https://wattlecreekplumbing.com.au/", "method": "text", "page_type": "footer", "in_footer": True, "credit": True}])
check("self-credit ('website by' its own name) costs nothing", "footer_credit" in R.score(f, OK_DNS)[2], False)

print("unreachable domain: no DNS answer on 5 runs over 14+ days")
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "unreachable"})
check("own domain, unreachable = risky 15, never invalid", (r[:2], R.main_reason(r[2], r[0])), (("risky", 15), "unreachable_domain"))
s = R.steps(r[2])
check("unreachable: domain warns, mail server unknown", (s["domain"], s["mail_server"]), ("warn", "unknown"))
check("typed, unreachable = risky", alone("jo@shop.com.au", {"status": "unreachable"})[0], "risky")

print("rules v3: domain one letter away (near_site_domain / near_provider_domain): spelling 0, a fix suggested, never invalid")
f, r = run("orders@bluegumbakry.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("1. own website, one letter missing", (f.near, f.suggestion, r[:2], m(f)),
      ("near_site_domain", "orders@bluegumbakery.com.au", ("unverified", 25), (52, "medium")))
f, r = run("info@smtihplumbing.com.au", "https://smithplumbing.com.au", "Smith Plumbing")
check("2. own website, two letters swapped", (f.near, f.suggestion, r[:2], m(f)),
      ("near_site_domain", "info@smithplumbing.com.au", ("unverified", 25), (20, "low")))
f = R.analyse("jo@bigpnd.com", "", "")
check("3. big provider (bigpond), typed on its own", (f.near, f.suggestion, alone("jo@bigpnd.com")[:2]),
      ("near_provider_domain", "jo@bigpond.com", ("unverified", 25)))
f, r = run("sales@optusnett.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("4. big provider (optusnet), on a business", (f.near, f.suggestion, r[0], m(f), "near_provider_domain" in r[2]),
      ("near_provider_domain", "sales@optusnet.com.au", "unverified", (45, "low"), True))
f, r = run("info@bluegumbakery.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
f2, r2 = run("sales@mail.bluegumbakery.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("5. same domain or its mail. subdomain = no flag", (f.near, r[:2], m(f)[1], f2.near, r2[:2], m(f2)[1]),
      ("", ("unverified", 30), "high", "", ("unverified", 30), "high"))
f = R.analyse("jo@ymail.com", "", "")
check("6. ymail.com (1 letter from gmail.com, but a real provider) = no flag", (f.near, alone("jo@ymail.com")[:2]), ("", ("unverified", 30)))
f = R.analyse("jo@gnail.com", "", "")
check("old typo list wins: gnail.com stays invalid (hard fail), not a warning", (f.hard, f.near, alone("jo@gnail.com")[:2]),
      ("typo_domain", "", ("invalid", 0)))
f, r = run("orders@bluegumbakry.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
m1 = R.match(f)[0]
f.near = ""
check("a near miss costs exactly 25 business-match points and the 5 spelling points", (R.match(f)[0] - m1, R.score(f, OK_DNS)[1] - r[1]), (25, 5))
check("one_edit: missing / extra / changed / swapped letter", [R.one_edit("gmal.com", "gmail.com"), R.one_edit("gmaill.com", "gmail.com"),
      R.one_edit("abd.com", "abc.com"), R.one_edit("gmial.com", "gmail.com")], [True, True, True, True])
check("one_edit: same or 2+ apart = no", [R.one_edit("gmail.com", "gmail.com"), R.one_edit("gmail.co.uk", "gmail.com"),
      R.one_edit("bakery.com.au", "bakers.net.au")], [False, False, False])
s = st("orders@bluegumbakry.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("steps: spelling and business warn", (s["spelling"], s["business"]), ("warn", "warn"))
print("  guard: versions of its own domain a business often owns are not a typo")
for what, e, site in (("hyphen only", "info@saltbushmotel.com.au", "https://saltbush-motel.com.au"),
                      ("plural s", "info@emberlanecafe.com.au", "https://emberlanecafes.com.au"),
                      ("digit at the end", "info@kauripointdental1.co.nz", "https://kauripointdental.co.nz"),
                      ("short name (under 5 letters)", "info@abd.com.au", "https://abc.com.au")):
    f, r = run(e, site, "Some Business")
    check(f"guard, {what}: no flag, no -25", (f.near, "near_site_domain" in r[2]), ("", False))
check("guard is for the website only: gmails.com is still a provider typo", R.analyse("jo@gmails.com", "", "").near, "near_provider_domain")
check("owned_variant: a letter really missing is not a variant", R.owned_variant("bluegumbakry.com.au", "bluegumbakery.com.au"), False)
check("steps, typed provider typo: spelling warns", st("jo@bigpnd.com", business=False)["spelling"], "warn")

print("rules v3: email events (email_check_5.sql): hard bounce = invalid 0, unsubscribed / complaint = suppressed 0")
f, base = run("info@shop.com.au", "https://shop.com.au", "Shop")
ev = lambda *e: R.score(f, OK_DNS, events=e)
check("no events", base[:2], ("unverified", 30))
check("hard bounce = invalid, score 0", (ev("hard_bounce")[:2], R.main_reason(ev("hard_bounce")[2], "invalid")), (("invalid", 0), "hard_bounce"))
check("unsubscribed = suppressed, score 0", ev("unsubscribed")[:2], ("suppressed", 0))
check("complaint = suppressed, score 0", ev("complaint")[:2], ("suppressed", 0))
check("sent / soft bounce change nothing", ev("sent", "soft_bounce"), base)
check("bounced AND unsubscribed = suppressed (never use wins)", ev("hard_bounce", "unsubscribed")[:2], ("suppressed", 0))
check("typed on its own + unsubscribed = suppressed",
      R.score(R.analyse("jo@shop.com.au", "", ""), OK_DNS, business=False, published=False, events=("unsubscribed",))[0], "suppressed")
check("steps: suppressed = every step skipped", set(R.steps(ev("unsubscribed")[2]).values()), {"skip"})
s = R.steps(ev("hard_bounce")[2])
check("steps: hard bounce fails the mailbox step (not our SMTP check)", (s["format"], s["domain"], s["smtp"], s["mailbox"]),
      ("pass", "pass", "off", "fail"))
check("best email: suppressed loses even to risky", R.best([("a@x.com", "suppressed", 0, True), ("b@x.com", "risky", 40, False)])[0], "b@x.com")

print("rules v4: parked = risky, no-reply / do-not-contact list = suppressed, role kept, mailbox answers")
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "parked"})
check("parked domain = risky 15, reason parked_domain", (r[:2], R.main_reason(r[2], r[0])), (("risky", 15), "parked_domain"))
check("steps: parked warns on the domain step", R.steps(r[2])["domain"], "warn")
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "null_mx"})
check("null MX = invalid", (r[0], r[2][0]), ("invalid", "null_mx"))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop")
dnc = R.score(f, OK_DNS, events=("do_not_contact",))
check("do-not-contact list = suppressed, flag on", (dnc[:2], R.do_not_contact(dnc[0], dnc[2]), R.main_reason(dnc[2], dnc[0])),
      (("suppressed", 0), True, "do_not_contact"))
hb = R.score(f, OK_DNS, events=("hard_bounce",))
check("hard bounce = invalid AND do not contact", (hb[0], R.do_not_contact(hb[0], hb[2])), ("invalid", True))
check("role address is flagged (no points lost), not rejected", (r[:2], "role" in r[2]), (("unverified", 30), True))
check("plain unverified: contact allowed", R.do_not_contact(r[0], r[2]), False)
f, r = run("sales@gmail.com", "https://shop.com.au", "Shop", smtp="rejected")
check("mailbox rejected (mail server said no) = invalid", (r[0], r[2][0]), ("invalid", "mailbox_not_found"))
f = R.analyse("shopcanberra@gmail.com", "shop.com.au", "Shop", sources=["meta"])
base = R.score(f, OK_DNS)
check("free mail off-site: business match capped at 69", (base[:2], m(f), R.main_reason(base[2], base[0])),
      (("unverified", 30), (69, "medium"), "free_not_on_site"))
check("mailbox accepted = verified 90; the business match stays medium", (R.score(f, OK_DNS, "accepted")[:2], m(f)[1]),
      (("verified", 90), "medium"))
ca = R.score(f, OK_DNS, "catch_all")
check("accept-all = risky 50", (ca[:2], "accept_all" in ca[2], "free_not_on_site" in ca[2]), (("risky", 50), True, True))
check("mailbox unknown = unknown 40", R.score(f, OK_DNS, "unknown")[:2], ("unknown", 40))
for st_, why in (("invalid", ["null_mx"]), ("risky", ["parked_domain"]), ("unknown", ["dns_failed"]), ("suppressed", ["no_reply"])):
    check(f"main reason for {st_}", R.main_reason(why, st_) != "", True)

print("rules v5: big disposable list, own website never disposable")
for e in ("kowara1172@obcma.com", "kow1172@obcma.com", "x@mail.obcma.com"):
    r = R.score(R.analyse(e, "", ""), OK_DNS, business=False, published=False)
    check(f"typed {e}: disposable = invalid", (r[0], r[2][0]), ("invalid", "disposable"))
check("list loaded (12k+ domains)", len(R.DISPOSABLE) > 10000, True)
f = R.analyse("info@obcma.com", "obcma.com", "Obcma Pty Ltd")
check("the business's own website domain is never disposable", f.hard, "")
check("gmail is not disposable", R.is_disposable("gmail.com"), False)

print("rules v3: website_old = found on the website (+5), like website")
pts = {s: R.match(run("hello@shop.com.au", "https://shop.com.au", "Shop", sources=s)[0])[0] for s in ((), ("website_old",), ("website",))}
check("business match: no source / website_old / website", list(pts.values()), [85, 90, 90])
f, r = run("info@partnerorg.org.au", "https://shop.com.au", "Shop", sources=["website_old"])
f2, r2 = run("info@partnerorg.org.au", "https://shop.com.au", "Shop")
check("website_old but another organisation's domain: no +5 (old crawl kept every address on the page)",
      (R.match(f)[0] - R.match(f2)[0], "found_on_website" in r[2]), (0, False))

print("typo BEFORE the @ (junaid@ vs junid@): looks the same without a mailbox check")
for e in ("junaid@x.com", "junid@x.com"):
    f = R.analyse(e, "", "Junaid Traders")
    check(f"typed, company 'Junaid Traders': {e}", (R.score(f, OK_DNS, "", True, False)[:2], m(f)), (("unverified", 30), (55, "medium")))
for e, want in (("junaid@xtrade.com.au", 100), ("junid@xtrade.com.au", 90)):
    f = R.analyse(e, "xtrade.com.au", "X Trade", people=[("junaid", "khan")], sources=["website"])
    check(f"collected, person Junaid on the site: {e} (business match)", R.match(f)[0], want)
check("only the mailbox test tells them apart", [box(sm, NORMAL, e)[:2] for e, sm in (("junaid@x.com", "accepted"), ("junid@x.com", "rejected"))],
      [("verified", 100), ("invalid", 0)])

print("best email of a business")
check("unverified beats a primary invalid", R.best([("a@x.com", "invalid", 0, True), ("b@x.com", "unverified", 30, False)])[0], "b@x.com")
check("unverified beats unknown beats risky", R.best([("a@x.com", "risky", 50, True), ("b@x.com", "unknown", 40, True),
                                                       ("c@x.com", "unverified", 30, False)])[0], "c@x.com")
check("verified beats unverified, even with a weaker business match", R.best([("a@x.com", "unverified", 30, True, 100),
                                                                             ("b@x.com", "verified", 90, False, 45)])[0], "b@x.com")
check("same status: the better business match wins", R.best([("a@x.com", "unverified", 30, True, 55),
                                                            ("b@x.com", "unverified", 30, False, 88)])[0], "b@x.com")
check("an old v5 status still ranks (old verify-job rows)", R.best([("a@x.com", "risky", 45, True), ("b@x.com", "likely_good", 80, False)])[0], "b@x.com")
f = R.analyse("info@shop.com.au", "shop.com.au", "Shop")
check("invalid / suppressed emails get no business match", [R.match_for(f, s)[:2] for s in ("unverified", "invalid", "suppressed")],
      [(85, "high"), (0, ""), (0, "")])

print("SMTP against a fake mail server on 127.0.0.1")
KNOWN = {"real@test.example"}


class FakeSMTP(socketserver.StreamRequestHandler):
    catch_all = False

    def handle(self):
        self.wfile.write(b"220 fake ESMTP\r\n")
        for line in self.rfile:
            cmd = line.decode().strip()
            up = cmd.upper()
            if up.startswith("EHLO"):
                self.wfile.write(b"250-fake\r\n250 OK\r\n")
            elif up.startswith(("HELO", "MAIL", "RSET")):
                self.wfile.write(b"250 OK\r\n")
            elif up.startswith("RCPT"):
                addr = cmd.split(":", 1)[1].strip().strip("<>").lower()
                ok = self.catch_all or addr in KNOWN
                self.wfile.write(b"250 OK\r\n" if ok else b"550 5.1.1 user unknown\r\n")
            elif up.startswith("QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"502 no\r\n")


srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeSMTP)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
S.PAUSE = 0.0
res, catch, _ = S.probe_domain(["127.0.0.1"], ["real@test.example", "nobody@test.example"], "check.local",
                               "verify@check.local", port=port, timeout=5)
check("mailbox answers", res, {"real@test.example": "accepted", "nobody@test.example": "rejected"})
check("not accept-all", catch, False)
FakeSMTP.catch_all = True
res, catch, _ = S.probe_domain(["127.0.0.1"], ["nobody@test.example"], "check.local", "verify@check.local", port=port, timeout=5)
check("accept-all server", (res["nobody@test.example"], catch), ("accepted", True))
srv.shutdown()

print("SMTP answers: rejected only when the server speaks about the mailbox")
for code, msg, want in (
        (250, "2.1.5 OK", "accepted"),
        (550, "5.1.1 The email account that you tried to reach does not exist.", "rejected"),          # Gmail
        (550, "5.2.1 The email account that you tried to reach is disabled.", "rejected"),             # Gmail
        (550, "5.4.1 Recipient address rejected: Access denied. AS(201806281)", "rejected"),           # Microsoft 365
        (550, "Requested action not taken: mailbox unavailable", "rejected"),                         # no code
        (550, "5.5.0 Requested action not taken: mailbox unavailable", "rejected"),                   # Outlook.com
        (550, "5.7.1 <x@y.com>: Recipient address rejected: Access denied", "unknown"),               # policy
        (554, "5.7.1 Service unavailable; Client host [1.2.3.4] blocked using zen.spamhaus.org", "blocked"),
        (550, "5.7.1 Service unavailable; client [192.0.2.10] blocked using Spamhaus. For removal please use "
              "https://check.spamhaus.org/", "blocked"),                                              # Hostinger, 2026-12-26
        (421, "4.7.0 [1.2.3.4] Our system has detected an unusual rate of unsolicited mail originating from your IP "
              "address.", "blocked"),                                                                 # Gmail reputation
        (550, "5.7.1 <verify@me.com>: Sender address rejected: not owned by user", "blocked"),
        (550, "<verify@me.com>: Sender address rejected: Domain not found", "blocked"),
        (550, "5.1.0 <verify@me.com>: Sender address rejected: User unknown", "blocked"),
        (550, "5.1.1 Client host 1.2.3.4 is on our block list", "blocked"),
        (550, "5.1.1 <x@y.com>: Recipient address rejected: User unknown in virtual mailbox table", "rejected"),
        (552, "5.2.2 The email account that you tried to reach is over quota.", "unknown"),           # full
        (452, "4.2.2 The email account that you tried to reach is over quota.", "unknown"),
        (450, "4.2.0 <x@y.com>: Recipient address rejected: Greylisted, try again later", "unknown"),
        (421, "4.7.0 Try again later, closing connection.", "unknown"),
        (252, "2.1.5 Cannot VRFY user, but will accept message", "unknown"),
        (550, "Administrative prohibition", "unknown")):
    check(f"{code} {msg[:60]}", S._verdict(code, msg.encode()), want)


class Silent(socketserver.StreamRequestHandler):      # takes the connection, never greets (like a VPN that blocks 25)
    def handle(self):
        time.sleep(3)


print("circuit breaker: a server that blocks us, a silent server, a busy server")


class BlockSMTP(FakeSMTP):                            # greets, then refuses our IP at RCPT (like Hostinger for a PBL IP)
    asked = 0

    def handle(self):
        self.wfile.write(b"220 fake ESMTP\r\n")
        for line in self.rfile:
            up = line.decode().strip().upper()
            if up.startswith("EHLO"):
                self.wfile.write(b"250-fake\r\n250 OK\r\n")
            elif up.startswith(("MAIL", "RSET")):
                self.wfile.write(b"250 2.1.0 Ok\r\n")
            elif up.startswith("RCPT"):
                BlockSMTP.asked += 1
                self.wfile.write(b"550 5.7.1 Service unavailable; client [192.0.2.7] blocked using Spamhaus.\r\n")
            elif up.startswith("QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return


class BusySMTP(FakeSMTP):                             # "try later" at RCPT (greylisting)
    def handle(self):
        self.wfile.write(b"220 fake ESMTP\r\n")
        for line in self.rfile:
            up = line.decode().strip().upper()
            if up.startswith("EHLO"):
                self.wfile.write(b"250 OK\r\n")
            elif up.startswith(("MAIL", "RSET")):
                self.wfile.write(b"250 OK\r\n")
            elif up.startswith("RCPT"):
                self.wfile.write(b"450 4.2.0 Greylisted, try again later\r\n")
            elif up.startswith("QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return


def serve_on(handler):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


srv, port = serve_on(BlockSMTP)
br = S.Breaker()
ems = ["a@test.example", "b@test.example", "c@test.example"]
res, catch, note = S.probe_domain(["127.0.0.1"], ems, "check.local", "verify@check.local", port=port, timeout=5, breaker=br)
check("blocked at RCPT: every address 'blocked' (never rejected)", (set(res.values()), catch), ({"blocked"}, None))
check("blocked: only ONE question asked on that connection", BlockSMTP.asked, 1)
check("blocked: host is 'blocked' in the breaker", (br.hosts["127.0.0.1"]["state"], br.allow("127.0.0.1")), ("blocked", False))
res, _, note = S.probe_domain(["127.0.0.1"], ems[:1], "check.local", "verify@check.local", port=port, timeout=5, breaker=br)
check("blocked host is not asked again: not_probed, no connection", (res, BlockSMTP.asked), ({"a@test.example": "not_probed"}, 1))
st_, host_, words_ = S.self_test(["127.0.0.1"], "check.local", "verify@check.local", port=port, timeout=5)
check("IP self test against a blocking server = blocked, with its words", (st_, "Spamhaus" in words_), ("blocked", True))
srv.shutdown()
srv, port = serve_on(FakeSMTP)
FakeSMTP.catch_all = False
KNOWN.add("verify@check.local")
check("IP self test against a server that knows our address = ok",
      S.self_test(["127.0.0.1"], "check.local", "verify@check.local", port=port, timeout=5)[0], "ok")
srv.shutdown()
srv, port = serve_on(Silent)
br = S.Breaker()
r1 = S.probe_domain(["127.0.0.1"], ems[:1], "check.local", "verify@check.local", port=port, timeout=1, breaker=br)[0]
check("silent server, 1st time: no_connect, host still allowed", (r1["a@test.example"], br.allow("127.0.0.1")), ("no_connect", True))
r2 = S.probe_domain(["127.0.0.1"], ems[:1], "check.local", "verify@check.local", port=port, timeout=1, breaker=br)[0]
check("silent server, 2nd time in a row: host paused", (r2["a@test.example"], br.hosts["127.0.0.1"]["state"], br.allow("127.0.0.1")),
      ("no_connect", "paused", False))
srv.shutdown()
srv, port = serve_on(BusySMTP)
br = S.Breaker()
res = S.probe_domain(["127.0.0.1"], ems[:2], "check.local", "verify@check.local", port=port, timeout=5, breaker=br)[0]
check("greylisting (4xx): unknown, host paused for a while", (set(res.values()), br.hosts["127.0.0.1"]["reason"]), ({"unknown"}, "temp_refused"))
srv.shutdown()
br = S.Breaker()
br.blocked("mx.example", 550, "blocked")
br.hosts["mx.example"]["until"] = S._now() - dt.timedelta(minutes=1)
check("a pause ends by itself", br.allow("mx.example"), True)
br.ok("mx.example")
check("a clear answer closes the breaker", (br.hosts["mx.example"]["state"], br.hosts["mx.example"]["fails"]), ("ok", 0))

print("which mail servers this machine asks (EMAIL_SMTP_PROVIDERS)")
import email_validate as V  # noqa: E402
check("default: Google only", V.smtp_providers({}), {"google"})
check("gmail.com's server is asked", V.probe_allowed(["gmail-smtp-in.l.google.com"], {"google"}), True)
check("Google Workspace server is asked", V.probe_allowed(["aspmx.l.google.com", "alt1.aspmx.l.google.com"], {"google"}), True)
check("Hostinger server is not asked from here", V.probe_allowed(["mx1.hostinger.com"], {"google"}), False)
check("'all' asks every server (a VPS)", V.probe_allowed(["mx1.hostinger.com"], V.smtp_providers({"EMAIL_SMTP_PROVIDERS": "all"})), True)
check("not_probed is never kept: decided again every time", V.smtp_fresh("not_probed", V.now()), False)
check("blocked is asked again after 6 hours", (V.smtp_fresh("blocked", V.now()),
                                               V.smtp_fresh("blocked", V.now() - dt.timedelta(hours=7))), (True, False))
cache = {"g.example": {"status": "ok", "mx": ["aspmx.l.google.com"]}, "h.example": {"status": "ok", "mx": ["mx1.hostinger.com"]}}
br_before = dict(V.BREAKER.hosts)
V.save_cache = lambda c: None                       # never touch the real DNS cache file in a test
V.BREAKER.blocked("aspmx.l.google.com", 550, "test")      # no network in this test: the Google host is 'blocked'
out = V.smtp_probe({"g.example": {"x@g.example"}, "h.example": {"y@h.example"}}, cache,
                   ("check.local", "verify@check.local", 25, {"google"}), V.NoRun(), quiet=True)
V.BREAKER.hosts.clear(); V.BREAKER.hosts.update(br_before)
check("smtp_probe: Hostinger domain not_probed, Google domain paused = not_probed (no connection made)",
      {k: v[0] for k, v in out.items()}, {"x@g.example": "not_probed", "y@h.example": "not_probed"})

print("relay: the SMTP talk on another host (EMAIL_SMTP_RELAY); here a local process stands in for SSH")
import json as _json, subprocess as _sp, sys as _sys  # noqa: E401,E402
_real_call = S._relay_call


def _local_relay(req, timeout):                      # the same file with --relay, JSON in / out, like over SSH
    p = _sp.run([_sys.executable, S.__file__, "--relay"], input=_json.dumps(req), stdout=_sp.PIPE, stderr=_sp.PIPE,
                universal_newlines=True, timeout=timeout)
    if p.returncode:
        raise OSError(p.stderr[-300:])
    return _json.loads(p.stdout)


S.RELAY, S._relay_call = "test@relay.example", _local_relay
srv, port = serve_on(BlockSMTP)
BlockSMTP.asked = 0
br, det = S.Breaker(), {}
res, catch, note = S.probe_domain(["127.0.0.1"], ems, "relay.example", "verify@check.local", port=port, timeout=5,
                                  detail=det, breaker=br)
check("relay: blocked server -> every address 'blocked', one question", (set(res.values()), BlockSMTP.asked), ({"blocked"}, 1))
check("relay: the block reaches OUR breaker (host blocked here)", (br.hosts["127.0.0.1"]["state"], br.allow("127.0.0.1")), ("blocked", False))
check("relay: the server's own words come back", "Spamhaus" in det.get("a@test.example", ""), True)
res, _, _ = S.probe_domain(["127.0.0.1"], ems[:1], "relay.example", "verify@check.local", port=port, timeout=5, breaker=br)
check("relay: a blocked host is not sent to the relay again", (res, BlockSMTP.asked), ({"a@test.example": "not_probed"}, 1))
srv.shutdown()
srv, port = serve_on(FakeSMTP)
FakeSMTP.catch_all = False
KNOWN.add("a@test.example")
br = S.Breaker()
res, catch, _ = S.probe_domain(["127.0.0.1"], ["a@test.example", "zz@test.example"], "relay.example", "verify@check.local",
                               port=port, timeout=5, breaker=br)
check("relay: accepted / rejected / not catch-all as on this machine", (res, catch, br.hosts["127.0.0.1"]["state"]),
      ({"a@test.example": "accepted", "zz@test.example": "rejected"}, False, "ok"))
check("relay: IP self test runs there too", S.self_test(["127.0.0.1"], "relay.example", "verify@check.local", port=port, timeout=5)[0], "ok")
srv.shutdown()


def _broken(req, timeout):
    raise OSError("relay relay.example: Permission denied (publickey)")


S._relay_call = _broken
res, _, note = S.probe_domain(["127.0.0.1"], ["a@test.example"], "relay.example", "verify@check.local", breaker=S.Breaker())
check("relay down: not_probed (never invalid), the reason kept", (res, "Permission denied" in note), ({"a@test.example": "not_probed"}, True))
check("relay down: self test says so", S.self_test(["127.0.0.1"], "relay.example", "verify@check.local")[0], "no_connect")
S.RELAY, S._relay_call = "", _real_call
env_r = {"EMAIL_SMTP_CHECK": "on", "EMAIL_CHECK_HELO": "yourdomain.example", "EMAIL_CHECK_FROM": "you@yourdomain.example",
         "EMAIL_SMTP_RELAY": "user@relay-host.example.net"}
check("relay in .env: HELO = the relay host's own name, every provider asked",
      V.smtp_ready(env_r), ("relay-host.example.net", "you@yourdomain.example", 25, {"all"}))
check("relay host with a port", (V.smtp_relay({"EMAIL_SMTP_RELAY": "u@h.example:2200"}), S.RELAY), ("h.example", "u@h.example:2200"))
check("no relay: this machine itself, Google only", (V.smtp_relay({}), V.smtp_providers({})), ("", {"google"}))
S.RELAY = ""

for handler, want in ((FakeSMTP, True), (Silent, False)):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    check(f"port 25 check with {'a greeting' if want else 'no greeting (VPN)'}",
          S.port25_open("127.0.0.1", timeout=1.5, port=srv.server_address[1]), want)
    srv.shutdown()

print(f"\n{'ALL TESTS PASSED' if not fails else f'{fails} TEST(S) FAILED'}")
raise SystemExit(1 if fails else 0)
