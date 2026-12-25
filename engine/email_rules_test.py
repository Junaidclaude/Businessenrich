"""
Tests for email_rules.py and email_smtp.py (no internet, no database):  python email_rules_test.py
The SMTP test talks to a FAKE mail server on this PC (127.0.0.1), never to a real one.
"""
import socketserver
import threading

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

print("scores")
f, r = run("info@smithplumbing.com.au", "https://www.smithplumbing.com.au", "Smith Plumbing", sources=["meta"])
check("own domain + MX = likely good", r[0], "likely_good")
f, r = run("smithplumbing@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing", sources=["meta"])
check("gmail with business name, only on Facebook: capped 69", (r[:2], "free_not_on_site" in r[2]), (("deliverable_unverified", 69), True))
f, r = run("smithplumbing@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing", sources=["website"])
check("gmail with business name, on its own website = likely good", r[0], "likely_good")
f, r = run("smithplumbing@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing", sources=["website_old"])
check("old Google scraper found it on the website = own website", r[0], "likely_good")
f = R.analyse("smithplumbing@gmail.com", R.own_site("https://facebook.com/smithplumbing", ""), "Smith Plumbing", sources=["website_old"])
check("'website' is a Facebook page (as the checker sees it): not its own website", (R.score(f, OK_DNS)[0], f.on_own_site),
      ("deliverable_unverified", False))
f, r = run("info@smithplumbing.com.au", "https://smithplumbing.com.au", "Smith Plumbing", sources=["meta"])
check("own-domain email from Facebook only: not capped", r[0], "likely_good")
f, r = run("kd77@gmail.com", "https://smithplumbing.com.au", "Smith Plumbing")
check("gmail without the name: no minus, deliverable", r[:2], ("deliverable_unverified", 55))
f, r = run("example@mysite.com", "https://shop.com.au", "Shop")
check("template address", r, ("invalid", 0, ["placeholder"]))
f, r = run("impallari@gmail.com", "https://shop.com.au", "Shop")
check("font designer", r[2], ["third_party_known"])
f, r = run("noreply@shop.com.au", "https://shop.com.au", "Shop")
check("no-reply = do not contact (suppressed), not invalid", (r, R.do_not_contact(r[0], r[2])), (("suppressed", 0, ["no_reply"]), True))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "nxdomain"})
check("domain does not exist", r, ("invalid", 2, ["domain_not_found"]))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns=None)
check("no DNS yet = unknown", r[0], "unknown")
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "no_mx"})
check("no MX, only an A record = warning, deliverable 60", r[:2], ("deliverable_unverified", 60))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "servfail"})
check("server failure, own domain = unknown", (r[0], R.main_reason(r[2], r[0])), ("unknown", "dns_failed"))
f, r = run("info@other.com.au", "https://shop.com.au", "Shop", dns={"status": "servfail"})
check("server failure, other domain = unknown, not invalid", r[0], "unknown")
f, r = run("j.smith@shop.com.au", "https://shop.com.au", "Shop", people=[("john", "smith")])
check("person on the site (last name)", ("named_match" in r[2], f.kind), (True, "personal"))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", smtp="rejected")
check("mailbox rejected", r[2], ["mailbox_not_found"])
f, r = run("nowra@shop.com.au", "https://shop.com.au", "Shop Nowra", places=["Nowra"])
check("branch", "branch_match" in r[2], True)

print("website name / other ending / name split over the email")
f, r = run("info@zambrero.com", "https://www.zambrero.com.au", "Zambrero Belconnen")
check("same name, other ending = same domain", (f.rel, r[0]), ("match", "likely_good"))
f = R.analyse("info@ambulance.vic.gov.au", "ambulance.nsw.gov.au", "Ambulance Station")
check("same name in another state's gov domain = not the same", f.rel, "other")
f, r = run("info_blch@ed.act.edu.au", "http://www.blch.act.edu.au", "Belconnen High School", sources=["meta"])
check("website name in the address", (r[0], "site_name_match" in r[2]), ("likely_good", True))
f, r = run("mhrt-mhrt@health.nsw.gov.au", "http://www.mhrt.nsw.gov.au", "Mental Health Review Tribunal")
check("website name = not random", (r[0], "random_looking" in r[2]), ("likely_good", False))
f, r = run("enquiries@stjohn.org.au", "http://www.stjohnact.com.au", "St John Ambulance ACT", sources=["meta"])
check("parent organisation domain", (r[0], "site_name_match" in r[2]), ("likely_good", True))
f, r = run("andrew.leigh.mp@aph.gov.au", "", "Andrew Leigh MP", sources=["meta"])
check("name split over the address", (r[0], "name_match" in r[2]), ("likely_good", True))
f, r = run("christina@tinataylor.com.au", "https://www.christinataylortherapy.com.au", "Christina Taylor Therapy")
check("first name + domain surname", r[0], "likely_good")
f, r = run("tina@tinataylor.com.au", "http://www.enhancingdesire.com.au", "Enhancing Desire Relationship Therapy")
check("unrelated domain stays risky", (r[0], "other_domain" in r[2]), ("risky", True))
f, r = run("kbcafe2019@gmail.com", "https://kbcafe.com.au", "Kingston Beach Cafe", sources=["website"])
check("gmail with the website name (found on the site)", r[0], "likely_good")
f, r = run("devanaescapecanberra@gmail.com", "http://devanaescape.com.au", "Sui Massage & Day Spa", sources=["meta"])
check("gmail = website name, website not the business", (r[:2], f.name_level), (("deliverable_unverified", 68), 1))
f, r = run("placeholderprofilellm@gmail.com", "https://shop.com.au", "Shop")
check("placeholder word inside", r[2], ["placeholder"])
f, r = run("mymail@mailservice.com", "https://livingwellpsych.com.au", "Living Well Psychology")
check("template 'mymail@'", r[2], ["placeholder"])
f, r = run("xkcdqwrtzp@gmail.com", "https://shop.com.au", "Shop")
check("random gmail = risky, 40", ("random_looking" in r[2], r[0], r[1]), (True, "risky", 40))

print("sharing")
pairs = []
for i in range(5):     # the same designer email on 5 unrelated businesses
    site = f"business{i}.com.au"
    pairs.append((R.analyse("hello@designer.com", site, f"Business{i} Psychology"), i, site, f"Business{i} Psychology"))
for i in range(4):     # a chain: 4 branches, email on their own domain
    pairs.append((R.analyse("info@headspace.org.au", "headspace.org.au", f"headspace Town{i}"), 10 + i,
                  "headspace.org.au", f"headspace Town{i}"))
R.apply_sharing(pairs)
check("designer email on 5 businesses", (pairs[0][0].share_rule, R.score(pairs[0][0], OK_DNS)[0]), ("third_party", "risky"))
check("chain on its own domain", (pairs[6][0].share_rule, R.score(pairs[6][0], OK_DNS)[0]), ("chain", "likely_good"))

pairs = []
for i in range(5):     # the designer's address on 5 client businesses + the designer's own listing
    site = f"client{i}.com.au"
    pairs.append((R.analyse("hello@pixelcraft.com", site, f"Client{i} Dental"), i, site, f"Client{i} Dental"))
pairs.append((R.analyse("hello@pixelcraft.com", "", "Pixelcraft Web Studio"), 9, "", "Pixelcraft Web Studio"))
R.apply_sharing(pairs)
check("owner of a shared address", (pairs[5][0].share_rule, R.score(pairs[5][0], OK_DNS)[0]), ("shared_owner", "likely_good"))
check("its clients", (pairs[0][0].share_rule, R.score(pairs[0][0], OK_DNS)[0]), ("third_party", "risky"))
pairs = [(R.analyse("kd77@gmail.com", "smithplumbing.com.au", "Smith Plumbing"), 1, "smithplumbing.com.au", "Smith Plumbing"),
         (R.analyse("kd77@gmail.com", "joneselectrical.com.au", "Jones Electrical"), 2, "joneselectrical.com.au", "Jones Electrical")]
R.apply_sharing(pairs)
check("2 unrelated businesses -10", (pairs[0][0].share_rule, R.score(pairs[0][0], OK_DNS)[:2]), ("shared_unrelated", ("risky", 45)))
pairs = [(R.analyse("sales@axisdigital.com.au", "iphonerepair.com.au", "iPhone Repair Canberra"), 1, "iphonerepair.com.au", "iPhone Repair Canberra"),
         (R.analyse("sales@axisdigital.com.au", "applefix.com.au", "Apple Fix Canberra"), 2, "applefix.com.au", "Apple Fix Canberra")]
R.apply_sharing(pairs)
check("2 listings on a parent domain = risky, not invalid", (pairs[0][0].share_rule, R.score(pairs[0][0], OK_DNS)[:2]),
      ("shared_unrelated", ("risky", 45)))

print("email on its own (typed / uploaded, no business)")
def alone(raw, dns=OK_DNS, smtp=""):
    return R.score(R.analyse(raw, "", ""), dns, smtp, business=False, published=False)
check("domain takes mail = deliverable 65 (never 'verified')", alone("info@smithplumbing.com.au")[:2], ("deliverable_unverified", 65))
check("gmail = same, free shown, no minus", (alone("jane.smith@gmail.com")[:2], "free_email" in alone("jane.smith@gmail.com")[2]),
      (("deliverable_unverified", 65), True))
check("random-looking = risky", alone("xkcdqwrtzp@gmail.com")[0], "risky")
check("no mail server = risky", alone("info@shop.com.au", {"status": "no_mx"})[0], "risky")
check("server failure = unknown, not invalid", alone("info@shop.com.au", {"status": "servfail"})[0], "unknown")
check("timeout = unknown, no DNS points", alone("info@shop.com.au", {"status": "error"})[:2], ("unknown", 50))
check("domain missing = invalid", alone("info@shop.com.au", {"status": "nxdomain"})[2], ["domain_not_found"])
check("typo = invalid + hint", (alone("info@gmail.con")[0], R.analyse("info@gmail.con", "", "").suggestion), ("invalid", "info@gmail.com"))
check("not looked up yet = unknown", alone("info@shop.com.au", None)[0], "unknown")
check("throw-away = invalid", alone("x@mailinator.com")[2], ["disposable"])

print("typed / uploaded emails: no 'valid' without the mailbox being confirmed")
check("two look-alike gmail addresses: both deliverable, not verified", [alone(e)[:2] for e in ("jo.sample@gmail.com", "jo.sampel@gmail.com")],
      [("deliverable_unverified", 65), ("deliverable_unverified", 65)])
check("main reason (typed) = domain takes mail", R.main_reason(alone("jo.sample@gmail.com")[2], "deliverable_unverified", business=False), "mx_ok")
f, r = run("tradie4521@gmail.com", "https://shop.com.au", "Shop")
check("main reason (business, gmail alone) = free email, no minus", (r[0], R.main_reason(r[2], r[0])), ("deliverable_unverified", "free_email"))
f, r = run("priya@otherfirm.com.au", "https://shop.com.au", "Shop", people=[("priya", "")])
f2, r2 = run("priya@otherfirm.com.au", "https://shop.com.au", "Shop")
check("named match: +15 on top of the domain points (no cap)", (r[1] - r2[1], "named_match" in r[2]), (15, True))
check("letters + digits without a vowel = random", [R.looks_random(x) for x in ("xq7zkw9p", "tradie4521", "nswrfs", "b2b4you")],
      [True, False, False, False])
check("mail server said yes = likely good (SMTP is off: never happens now)", alone("jane@shop.com.au", smtp="accepted")[:2], ("likely_good", 80))
check("mail server said no = invalid", alone("jane@shop.com.au", smtp="rejected")[:2], ("invalid", 2))
check("random stays risky", alone("xkcdqwrtzp@gmail.com")[0], "risky")
f = R.analyse("info@shop.com.au", "shop.com.au", "Shop")
check("typed with its company: at most 69, deliverable", R.score(f, OK_DNS, published=False)[:2], ("deliverable_unverified", 69))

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
check("gmail with a person's last name, on the site: +15 -> likely good 75", r[:2], ("likely_good", 75))
f, r = run("ann@shop.com.au", "https://shop.com.au", "Shop", people=[("jo", "ng")])
check("2-letter names never match", "named_match" in r[2], False)
f, r = run("hello@gmail.com", "https://shop.com.au", "Shop", sources=["meta", "website_old", "website"])
check("same email in Overture + Google + website = +15", ("all_sources_agree" in r[2], r[1]), (True, 75))
f, r = run("hello@gmail.com", "https://shop.com.au", "Shop", sources=["foursquare", "website_old"])
check("2 of 3 agree = +10 (v3: website_old is 'found on the website' too, +5)", ("sources_agree" in r[2], r[1]), (True, 70))
ev = [{"page_url": "https://client.com.au/", "method": "text", "page_type": "footer", "in_footer": True, "credit": True}]
f = R.analyse("studio@pixelweb.com.au", "client.com.au", "Client Cafe", evidence=ev)
check("in 'designed by' text = footer credit, risky", (f.credit, R.score(f, OK_DNS)[0], "footer_credit" in R.score(f, OK_DNS)[2]),
      (True, "risky", True))
ev = [{"page_url": "https://shop.com.au/contact-us", "method": "mailto", "page_type": "contact", "in_footer": False, "credit": False}]
f, r = run("hello@gmail.com", "https://shop.com.au", "Shop")
f2 = R.analyse("hello@gmail.com", "shop.com.au", "Shop", evidence=ev)
check("mailto on the contact page = +5", R.score(f2, OK_DNS)[1] - r[1], 5)
pairs = [(R.analyse("web@agency.com.au", f"site{i}.com.au", f"Firm{i}",
                    evidence=[{"page_url": f"https://site{i}.com.au/", "method": "text", "page_type": "other",
                               "in_footer": False, "credit": False}]), i, f"site{i}.com.au", f"Firm{i}") for i in range(3)]
R.apply_sharing(pairs)
check("seen on 3 different websites = third party", pairs[0][0].share_rule, "third_party")

print("steps (the website's pass / warning / fail view)")
def st(raw, site="", name="", dns=OK_DNS, business=True):
    reasons = run(raw, site, name, dns)[1][2] if business else alone(raw, dns)[2]
    return R.steps(reasons, business)
s = st("logo@2x.png")
check("file name: format fails, rest not reached", (s["format"], s["spelling"], s["shared"]), ("fail", "skip", "skip"))
s = st("info@gmail.con", business=False)
check("typo: spelling fails after format passed", (s["format"], s["spelling"], s["domain"]), ("pass", "fail", "skip"))
s = st("x@mailinator.com", business=False)
check("throw-away: blocklist fails", (s["template"], s["blocklist"]), ("skip", "fail"))
s = st("example@mysite.com", business=False)
check("template address: template fails", (s["blocklist"], s["template"], s["domain"]), ("pass", "fail", "skip"))
s = st("info@shop.com.au", dns={"status": "nxdomain"}, business=False)
check("missing domain: gates 1-4 pass, domain fails", (s["template"], s["domain"], s["mail_server"]), ("pass", "fail", "skip"))
s = st("info@shop.com.au", dns={"status": "null_mx"}, business=False)
check("takes no email: domain passes, mail server fails", (s["domain"], s["mail_server"]), ("pass", "fail"))
s = st("info@shop.com.au", "shop.com.au", "Shop")
check("good business email: all pass, mailbox not tested", (set(s.values()) - {"pass"}, s["mailbox"]), ({"off"}, "off"))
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
check("own domain, unreachable = risky at most 49, never invalid", (r[0], r[1] <= 49, R.main_reason(r[2], r[0])), ("risky", True, "unreachable_domain"))
s = R.steps(r[2])
check("unreachable: domain warns, mail server unknown", (s["domain"], s["mail_server"]), ("warn", "unknown"))
check("typed, unreachable = risky", alone("jo@shop.com.au", {"status": "unreachable"})[0], "risky")

print("rules v3: domain one letter away (near_site_domain / near_provider_domain): -25 and a fix, never invalid")
f, r = run("orders@bluegumbakry.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("1. own website, one letter missing", (f.near, f.suggestion, r[0], r[1]),
      ("near_site_domain", "orders@bluegumbakery.com.au", "deliverable_unverified", 52))
f, r = run("info@smtihplumbing.com.au", "https://smithplumbing.com.au", "Smith Plumbing")
check("2. own website, two letters swapped", (f.near, f.suggestion, r[0], r[1]),
      ("near_site_domain", "info@smithplumbing.com.au", "risky", 20))
f = R.analyse("jo@bigpnd.com", "", "")
check("3. big provider (bigpond), typed on its own", (f.near, f.suggestion, alone("jo@bigpnd.com")[:2]),
      ("near_provider_domain", "jo@bigpond.com", ("risky", 40)))
f, r = run("sales@optusnett.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("4. big provider (optusnet), on a business", (f.near, f.suggestion, r[0], "near_provider_domain" in r[2]),
      ("near_provider_domain", "sales@optusnet.com.au", "risky", True))
f, r = run("info@bluegumbakery.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
f2, r2 = run("sales@mail.bluegumbakery.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
check("5. same domain or its mail. subdomain = no flag", (f.near, r[0], f2.near, r2[0]), ("", "likely_good", "", "likely_good"))
f = R.analyse("jo@ymail.com", "", "")
check("6. ymail.com (1 letter from gmail.com, but a real provider) = no flag", (f.near, alone("jo@ymail.com")[0]),
      ("", "deliverable_unverified"))
f = R.analyse("jo@gnail.com", "", "")
check("old typo list wins: gnail.com stays invalid (hard fail), not -25", (f.hard, f.near, alone("jo@gnail.com")[:2]),
      ("typo_domain", "", ("invalid", 0)))
f, r = run("orders@bluegumbakry.com.au", "https://bluegumbakery.com.au", "Blue Gum Bakery")
f.near = ""
check("the penalty is exactly 25 points", R.score(f, OK_DNS)[1] - r[1], 25)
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

print("rules v3: email events (email_check_5.sql): hard bounce = invalid 2, unsubscribed / complaint = suppressed 0")
f, base = run("info@shop.com.au", "https://shop.com.au", "Shop")
ev = lambda *e: R.score(f, OK_DNS, events=e)
check("no events", base[:2], ("likely_good", 85))
check("hard bounce = invalid, score 2", (ev("hard_bounce")[:2], R.main_reason(ev("hard_bounce")[2], "invalid")), (("invalid", 2), "hard_bounce"))
check("unsubscribed = suppressed, score 0", ev("unsubscribed")[:2], ("suppressed", 0))
check("complaint = suppressed, score 0", ev("complaint")[:2], ("suppressed", 0))
check("sent / soft bounce change nothing", ev("sent", "soft_bounce"), base)
check("bounced AND unsubscribed = suppressed (never use wins)", ev("hard_bounce", "unsubscribed")[:2], ("suppressed", 0))
check("typed on its own + unsubscribed = suppressed",
      R.score(R.analyse("jo@shop.com.au", "", ""), OK_DNS, business=False, published=False, events=("unsubscribed",))[0], "suppressed")
check("steps: suppressed = every step skipped", set(R.steps(ev("unsubscribed")[2]).values()), {"skip"})
s = R.steps(ev("hard_bounce")[2])
check("steps: hard bounce fails the mailbox step", (s["format"], s["domain"], s["mailbox"]), ("pass", "pass", "fail"))
check("best email: suppressed loses even to risky", R.best([("a@x.com", "suppressed", 0, True), ("b@x.com", "risky", 40, False)])[0], "b@x.com")

print("rules v4: parked = risky, no-reply / do-not-contact list = suppressed, role kept, mailbox API answers")
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "parked"})
check("parked domain = risky (at most 49), reason parked_domain", (r[0], r[1] <= 49, R.main_reason(r[2], r[0])), ("risky", True, "parked_domain"))
check("steps: parked warns on the domain step", R.steps(r[2])["domain"], "warn")
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop", dns={"status": "null_mx"})
check("null MX = invalid", (r[0], r[2][0]), ("invalid", "null_mx"))
f, r = run("info@shop.com.au", "https://shop.com.au", "Shop")
dnc = R.score(f, OK_DNS, events=("do_not_contact",))
check("do-not-contact list = suppressed, flag on", (dnc[:2], R.do_not_contact(dnc[0], dnc[2]), R.main_reason(dnc[2], dnc[0])),
      (("suppressed", 0), True, "do_not_contact"))
hb = R.score(f, OK_DNS, events=("hard_bounce",))
check("hard bounce = invalid AND do not contact", (hb[0], R.do_not_contact(hb[0], hb[2])), ("invalid", True))
check("role address is flagged, not rejected", (r[0], "role" in r[2]), ("likely_good", True))
check("plain likely good: contact allowed", R.do_not_contact(r[0], r[2]), False)
f, r = run("sales@gmail.com", "https://shop.com.au", "Shop", smtp="rejected")
check("mailbox API rejected = invalid", (r[0], r[2][0]), ("invalid", "mailbox_not_found"))
f = R.analyse("shopcanberra@gmail.com", "shop.com.au", "Shop", sources=["meta"])
base = R.score(f, OK_DNS)
check("free mail off-site: capped at 69", (base[0], base[1]), ("deliverable_unverified", 69))
check("mailbox accepted lifts the cap", R.score(f, OK_DNS, "accepted")[0], "likely_good")
ca = R.score(f, OK_DNS, "catch_all")
check("catch-all keeps the cap (and -5)", (ca[1] <= 69, "accept_all" in ca[2], "free_not_on_site" in ca[2]), (True, True, True))
check("mailbox unknown keeps the status", R.score(f, OK_DNS, "unknown")[:2], base[:2])
for st_, why in (("invalid", ["null_mx"]), ("risky", ["parked_domain"]), ("unknown", ["dns_failed"]), ("suppressed", ["no_reply"])):
    check(f"main reason for {st_}", R.main_reason(why, st_) != "", True)

print("rules v5: big disposable list, own website never disposable, API disposable")
for e in ("kowara1172@obcma.com", "kow1172@obcma.com", "x@mail.obcma.com"):
    r = R.score(R.analyse(e, "", ""), OK_DNS, business=False, published=False)
    check(f"typed {e}: disposable = invalid", (r[0], r[2][0]), ("invalid", "disposable"))
check("list loaded (12k+ domains)", len(R.DISPOSABLE) > 10000, True)
f = R.analyse("info@obcma.com", "obcma.com", "Obcma Pty Ltd")
check("the business's own website domain is never disposable", f.hard, "")
f = R.analyse("info@smithplumbing.com.au", "smithplumbing.com.au", "Smith Plumbing")
check("API says disposable = invalid", R.score(f, OK_DNS, "disposable")[:3], ("invalid", 2, ["disposable"]))
check("gmail is not disposable", R.is_disposable("gmail.com"), False)

print("rules v3: website_old = found on the website (+5), like website")
pts = {s: run("hello@shop.com.au", "https://shop.com.au", "Shop", sources=s)[1][1] for s in ((), ("website_old",), ("website",))}
check("no source / website_old / website", list(pts.values()), [85, 90, 90])
f, r = run("info@partnerorg.org.au", "https://shop.com.au", "Shop", sources=["website_old"])
f2, r2 = run("info@partnerorg.org.au", "https://shop.com.au", "Shop")
check("website_old but another organisation's domain: no +5 (old crawl kept every address on the page)",
      (r[1] - r2[1], "found_on_website" in r[2]), (0, False))

print("typo BEFORE the @ (junaid@ vs junid@): looks the same without a mailbox check")
for e in ("junaid@x.com", "junid@x.com"):
    check(f"typed, company 'Junaid Traders': {e}", R.score(R.analyse(e, "", "Junaid Traders"), OK_DNS, "", True, False)[:2],
          ("deliverable_unverified", 55))
for e, want in (("junaid@xtrade.com.au", 99), ("junid@xtrade.com.au", 90)):
    f = R.analyse(e, "xtrade.com.au", "X Trade", people=[("junaid", "khan")], sources=["website"])
    check(f"collected, person Junaid on the site: {e}", R.score(f, OK_DNS)[1], want)

print("best email of a business")
check("likely good beats primary invalid", R.best([("a@x.com", "invalid", 0, True), ("b@x.com", "likely_good", 80, False)])[0], "b@x.com")
check("deliverable beats unknown beats risky", R.best([("a@x.com", "risky", 45, True), ("b@x.com", "unknown", 50, True),
                                                        ("c@x.com", "deliverable_unverified", 55, False)])[0], "c@x.com")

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

print(f"\n{'ALL TESTS PASSED' if not fails else f'{fails} TEST(S) FAILED'}")
raise SystemExit(1 if fails else 0)
