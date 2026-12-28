"""
Email check RULES (no network, no database): clean an email, check its form and score it. Used by email_validate.py;
tested by email_rules_test.py.

Rules v6: TWO numbers per email.
1. score 0-100 = how sure we are that the MAILBOX exists. Each test adds only what it proves (POINTS):
       format 5 | spelling 5 | blocklist (throw-away service, template address, known third party) 5 |
       domain exists 5 | mail server (MX) 10 (only an A / AAAA address: 5) | the mail server answered our check 10 |
       mailbox accepted 50 (by a server that says yes to every address: 10) | a made-up address was refused 10.
   A failed must-pass test = invalid (score 0). DNS alone reaches at most 30, so it is never called valid.
2. match_score 0-100 and business_match high (70+) | medium (50-69) | low = how well the email fits the business it
   was found on (only for a company's emails; '' for an email on its own). Start 55:
       + who it belongs to (one of these, the person's name on top): same domain as the website +30 | company /
         website name in the email +22 (part +10) | free mail (gmail...) with the company name +22 (part +10) |
         free mail on its own 0 | no website to compare 0 | some other domain -10 | first or last name of a person
         found on that site +15
       + branch / suburb name +3
       + evidence (together at most +20): listing the company manages +8 | found on its website +5 | Facebook page
         +3 | on a contact / about page +5 | in the site's structured data (JSON-LD) +3 (these at most +12) | the
         same email in 2 of Overture / Google / the website +10, in all 3 +15
       - shared (the worst one counts): on 3+ unrelated companies or websites -50 | in "site by / designed by /
         powered by" text -40 | 2 unrelated companies -10 (0 when the domain is not theirs) | many listings on a
         domain that is not theirs -15
       - one letter away from its own website's domain -25
       free mail not found on the company's OWN website (only in listings): at most 69 (medium).
Status (decided by the tests, not by a score band):
   verified    the mail server accepted the mailbox (score 80-100: 100 = every test passed; made-up-address test
               unclear -10, near-miss domain -5, no MX record -5)
   unverified  format, domain and mail server are fine, the mailbox was not tested (score 20-30)
   risky       the mail server says yes to every address (accept-all), a parked / for-sale domain, or a domain that
               gave no DNS answer on 5 runs over 14+ days (unreachable_domain). An accept-all email gets one of 3
               levels (catch_all_level): likely good +15 (published on its own website / contact page / JSON-LD, seen
               by 2+ sources, a person's name from that site, or a role address), likely bad -10 (a near-miss domain,
               or random-looking and not published), unsure 0 (nothing either way). Still risky: no SMTP test can
               tell a real mailbox from a made-up one there; only a bounce can.
   unknown     no clear answer yet: DNS gave none (timeout, server failure), the mail server gave none or could not
               be reached, the mail server refused OUR checker (its IP on a blocklist: smtp_ip_blocked), or we did
               not ask it from this IP (smtp_not_probed); asked again later. Never invalid.
   invalid     a must-pass test failed: not an email / file name / text glued to the end / typo in the domain (a
               fix is SUGGESTED, the email is never changed) / throw-away service / template or placeholder / known
               third party / domain does not exist / domain takes no mail (null MX, or no MX and no address) / the
               mail server said the mailbox does not exist / an email to it bounced hard
   suppressed  DO NOT CONTACT (email_checks.do_not_contact = true): a no-reply address, unsubscribed, a spam
               complaint, the do-not-contact list (email_events). A hard bounce is invalid AND do not contact.
Flags (shown, no points): role address (info@, sales@), free mail, looks random.
Near-miss domain: one edit away (a letter added, removed, changed, or two neighbours swapped) from the business's own
    website domain (near_site_domain) or from a big provider's domain (near_provider_domain: gmail, outlook, hotmail,
    yahoo, icloud, bigpond, optusnet): a fix is SUGGESTED and the spelling test gives 0; never invalid.
No DNS answer is never a fail: unknown, asked again after 12 hours; no answer on 5 runs in a row over 14+ days =
    unreachable_domain (risky), asked again every 30 days.
ALGO_VERSION: raise it when the rules change, so the next run scores every email again.
"""
import os
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlparse

ALGO_VERSION = 6                              # 6: score = is the MAILBOX there (points per test); business fit apart
                                              # 5: big disposable list (lists/disposable_domains.txt)
                                              # 4: parked = risky, no-reply = do not contact
                                              # 3: near-miss domains, website_old +5, email events
POINTS = {"format": 5, "spelling": 5, "blocklist": 5, "domain": 5, "mail_server": 10, "smtp": 10, "mailbox": 50,
          "catch_all": 10}                    # what each test proves (the website shows the same table)
NO_MX_POINTS = 5                              # only an A / AAAA address: mail may still arrive (RFC 5321 5.1)
ACCEPT_ALL_POINTS = 10                        # "accepted" by a server that says yes to every address: proves little
CATCH_ALL_LEVELS = {"catch_all_likely_good": 15, "catch_all_unsure": 0, "catch_all_likely_bad": -10}   # on top of it
STATUSES = ("verified", "unverified", "risky", "unknown", "invalid", "suppressed")
OLD_STATUSES = ("likely_good", "deliverable_unverified", "valid")   # rules v1-v5, still in old verify-job results
MATCH_START, MATCH_HIGH, MATCH_MEDIUM = 55, 70, 50   # business_match: high 70+, medium 50-69, low below
FREE_OFF_SITE_MAX = 69                        # free mail not seen on the company's own website: at most medium
NEAR_MIN_NAME = 5                             # near_site_domain: names shorter than this are not compared (ava / ama)
NEAR_PENALTY = 25                             # near_site_domain: business match points off (not invalid)
# big providers: a domain one edit away from these (and not a free-mail domain itself) is probably a typo
BIG_PROVIDERS = ("gmail.com", "outlook.com", "outlook.com.au", "hotmail.com", "hotmail.com.au", "yahoo.com", "yahoo.com.au",
                 "icloud.com", "bigpond.com", "bigpond.net.au", "bigpond.com.au", "optusnet.com.au")
SUPPRESS_EVENTS = ("unsubscribed", "complaint", "do_not_contact")   # email_events that stop an address for good
DNC_REASONS = SUPPRESS_EVENTS + ("no_reply",)                        # status suppressed = do not contact

# ------------------------------------------------------------------------------------------------ word lists
FREE = set("""
gmail.com googlemail.com hotmail.com hotmail.com.au hotmail.co.nz hotmail.co.uk outlook.com outlook.com.au
outlook.co.nz live.com live.com.au live.co.nz live.co.uk msn.com windowslive.com yahoo.com yahoo.com.au yahoo.co.nz
yahoo.co.uk ymail.com rocketmail.com icloud.com me.com mac.com aol.com protonmail.com proton.me pm.me zoho.com
zohomail.com gmx.com gmx.net mail.com email.com usa.com yandex.com fastmail.com fastmail.fm tutanota.com hushmail.com
bigpond.com bigpond.net.au bigpond.com.au telstra.com optusnet.com.au iinet.net.au westnet.com.au internode.on.net
tpg.com.au dodo.com.au ozemail.com.au adam.com.au aapt.net.au people.net.au netspace.net.au chariot.net.au
exetel.com.au iprimus.com.au primus.com.au tassie.net.au activ8.net.au skymesh.com.au
xtra.co.nz slingshot.co.nz orcon.net.nz clear.net.nz paradise.net.nz ihug.co.nz actrix.co.nz vodafone.co.nz
inspire.net.nz kinect.co.nz snap.net.nz woosh.co.nz wave.co.nz farmside.co.nz maxnet.co.nz xnet.co.nz callplus.net.nz
comcast.net att.net sbcglobal.net verizon.net cox.net charter.net earthlink.net bellsouth.net optonline.net
frontier.com windstream.net centurylink.net roadrunner.com rr.com juno.com netzero.net
btinternet.com sky.com virginmedia.com talktalk.net ntlworld.com blueyonder.co.uk
""".split())

DISPOSABLE = set("""
mailinator.com guerrillamail.com guerrillamail.net sharklasers.com grr.la 10minutemail.com 10minutemail.net
tempmail.com temp-mail.org tempmailo.com tempail.com yopmail.com yopmail.fr trashmail.com trashmail.de getnada.com
nada.email dispostable.com maildrop.cc throwawaymail.com fakeinbox.com mailnesia.com mintemail.com emailondeck.com
mohmal.com moakt.com burnermail.io mailcatch.com spamgourmet.com discard.email mytemp.email inboxkitten.com
tempinbox.com spambox.us mailpoof.com getairmail.com throwam.com temp-mail.io tempmail.net 1secmail.com 1secmail.org
1secmail.net emailfake.com fakemail.net tempr.email mailtemp.net
armyspy.com cuvox.de dayrep.com einrot.com fleckens.hu gustr.com jourrapide.com rhyta.com superrito.com teleworm.us
""".split())
DISPOSABLE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lists", "disposable_domains.txt")


def _load_disposable(path=DISPOSABLE_FILE):
    """the big community list of throw-away domains (engine/disposable_update.py keeps it up to date); none = only
    the domains written above"""
    try:
        with open(path, encoding="utf-8") as fh:
            return {ln.strip().lower() for ln in fh if ln.strip() and not ln.startswith("#")}
    except OSError:
        return set()


DISPOSABLE |= _load_disposable()


def is_disposable(domain):
    """the domain or one of its parent domains (mail.obcma.com -> obcma.com) is a throw-away service"""
    parts = (domain or "").split(".")
    return any(".".join(parts[i:]) in DISPOSABLE for i in range(len(parts) - 1))


# template / example domains: any address on them is a placeholder
PLACEHOLDER_DOMAINS = set("""
example.com example.org example.net example.edu example.com.au mysite.com domain.com yourdomain.com your-domain.com
yourdomain.com.au yoursite.com yourwebsite.com website.com yourcompany.com company.com mycompany.com test.com
testing.com sample.com xyz.com domain.tld emailaddress.com sitename.com businessname.com yourbusiness.com
""".split())
# local parts that are always placeholders, and ones that are placeholders unless on the business's own domain
PLACEHOLDER_LOCAL_ALWAYS = set("""
example yourname your.name your_name yourmail youremail your.email your-email your_email your firstname first.name
first_name firstname.lastname first.last name.surname john.doe johndoe jane.doe janedoe filler placeholder someone
somebody username emailaddress email.address
""".split())
PLACEHOLDER_LOCAL_WEAK = set("""name email user test testing test123 abc abc123 xyz xxx sample demo dummy me you address mymail myemail
youraddress""".split())
# words that make any local part a placeholder (placeholderprofilellm@gmail.com)
PLACEHOLDER_IN_LOCAL = ("placeholder", "yourname", "youremail", "loremipsum")

# addresses that come from website templates, fonts and tools, never from the business itself
THIRD_PARTY_DOMAINS = set("""
sentry.io ingest.sentry.io sentry.wixpress.com sentry-next.wixpress.com wixpress.com latofonts.com impallari.com
typemade.mx rfuenzalida.com sansoxygen.com eyebytes.com ndiscovered.com newtypography.co.uk pixelspread.com
indiantypefoundry.com sorkintype.com cyreal.org fontfabric.com w3.org schema.org cloudwaysapps.com godaddy.com
squarespace.com weebly.com jimdo.com
""".split())
THIRD_PARTY_EMAILS = set("""
impallari@gmail.com julieta.ulanovsky@gmail.com aajohan@gmail.com wweeiihhuuaanngg@gmail.com
""".split())

NO_REPLY = set("""
noreply no-reply no_reply donotreply do-not-reply do_not_reply dontreply mailer-daemon mailerdaemon postmaster
bounce bounces unsubscribe
""".split())

ROLE = set("""
info information admin administration administrator office contact contactus enquiries enquiry inquiries inquiry hello
hi hey sales support help helpdesk service services customerservice customercare care accounts account accounting
billing invoices invoice finance payments reception frontdesk bookings booking book reservations reserve appointments
appointment mail email team staff hr jobs careers career recruitment recruiting marketing media press pr news
newsletter events orders order shop store retail wholesale trade manager management general gm studio clinic practice
practicemanager feedback complaints privacy legal compliance it tech webmaster web website online social community
fundraising donations donate volunteer volunteers membership members partners partnerships enrol enrolments
enrollments admissions school library rentals leasing property propertymanagement abuse security operations ops
dispatch warehouse projects quotes quote estimates bookkeeping payroll communications comms
""".split())

FILE_EXT = set("png jpg jpeg gif svg webp bmp ico tif tiff css js json xml php html htm aspx mp4 mov avi woff woff2 ttf eot pdf".split())

TYPO = {
    "gmial.com": "gmail.com", "gmai.com": "gmail.com", "gmail.co": "gmail.com", "gmail.cm": "gmail.com",
    "gmal.com": "gmail.com", "gamil.com": "gmail.com", "gnail.com": "gmail.com", "gmaill.com": "gmail.com",
    "gmail.con": "gmail.com", "gmail.om": "gmail.com", "gmail.comm": "gmail.com", "gmsil.com": "gmail.com",
    "gmail.c": "gmail.com", "hotmial.com": "hotmail.com", "hotmai.com": "hotmail.com", "hotmail.co": "hotmail.com",
    "hotmail.con": "hotmail.com", "hotmal.com": "hotmail.com", "homail.com": "hotmail.com", "hotnail.com": "hotmail.com",
    "hotmail.c": "hotmail.com", "outlok.com": "outlook.com", "outloo.com": "outlook.com", "outlook.co": "outlook.com",
    "outlook.con": "outlook.com", "outlook.c": "outlook.com", "yaho.com": "yahoo.com", "yahooo.com": "yahoo.com",
    "yahoo.con": "yahoo.com", "yahoo.com.a": "yahoo.com.au", "bigpond.con": "bigpond.com", "bigpong.com": "bigpond.com",
    "bigpond.co": "bigpond.com", "bigond.com": "bigpond.com", "bigpond.c": "bigpond.com", "icloud.co": "icloud.com",
    "iclod.com": "icloud.com", "xtra.co": "xtra.co.nz", "xtra.nz": "xtra.co.nz", "optusnet.com": "optusnet.com.au",
    "bigpond.net": "bigpond.net.au", "iinet.com.au": "iinet.net.au",
}
TLD_TYPO = {".con": ".com", ".cmo": ".com", ".comm": ".com", ".coom": ".com", ".vom": ".com", ".xom": ".com",
            ".c0m": ".com", ".com.a": ".com.au", ".comau": ".com.au", ".con.au": ".com.au", ".co.n": ".co.nz",
            ".conz": ".co.nz", ".cmo.au": ".com.au"}

# public suffixes with more than one label (enough for AU / NZ / UK / US data); state government counts as a suffix,
# so health.nsw.gov.au and ipc.nsw.gov.au are DIFFERENT organisations
SUFFIXES = set("""
com.au net.au org.au edu.au gov.au asn.au id.au csiro.au info.au
act.gov.au nsw.gov.au nt.gov.au qld.gov.au sa.gov.au tas.gov.au vic.gov.au wa.gov.au
act.edu.au nsw.edu.au nt.edu.au qld.edu.au sa.edu.au tas.edu.au vic.edu.au wa.edu.au catholic.edu.au
co.nz net.nz org.nz govt.nz ac.nz school.nz geek.nz gen.nz iwi.nz maori.nz kiwi.nz mil.nz health.nz cri.nz
co.uk org.uk me.uk ltd.uk plc.uk net.uk ac.uk gov.uk sch.uk nhs.uk police.uk
com.sg com.my co.in co.za com.br co.jp com.cn com.hk co.id com.ph
""".split())

# website builders, listing and booking sites: a "website" on them says nothing about the business's own domain
PLATFORM_SITES = set("""
wixsite.com wix.com wixstudio.com square.site squareup.com square.com placeweb.site weebly.com wordpress.com
blogspot.com blogspot.com.au business.site godaddysites.com squarespace.com webnode.com webnode.page jimdosite.com
jimdofree.com mystrikingly.com strikingly.com carrd.co linktr.ee facebook.com fb.com instagram.com google.com
yelp.com yelp.com.au stayz.com.au airbnb.com airbnb.com.au booking.com parkopedia.com.au myshopify.com bigcartel.com
ueniweb.com setmore.com tiktok.com linkedin.com twitter.com x.com youtube.com truelocal.com.au yellowpages.com.au
hotfrog.com.au localsearch.com.au healthengine.com.au hotdoc.com.au mindbodyonline.com fresha.com timely.com.au
cliniko.com halaxy.com tryperdiem.com bopple.app mryum.com toasttab.com opentable.com opentable.com.au quandoo.com.au
calendly.com acuityscheduling.com trademe.co.nz forms.gle clubspark.kiwi clubspark.com.au site123.me webflow.io
netlify.app vercel.app github.io eventbrite.com eventbrite.com.au meetup.com jotform.com typeform.com
outlook.com beacons.ai book.app lnk.bio bio.link linkin.bio msha.ke taplink.cc solo.to campsite.bio linkpop.com stan.store
tap.bio about.me canva.site notion.site g.page goo.gl bit.ly tinyurl.com wa.me t.me mailchi.mp yolasite.com webs.com
""".split())
# link wrappers: the real website is inside the link (?url= / ?q= / ?u=)
REDIRECTORS = {"safelinks.protection.outlook.com": "url", "google.com": "q", "l.facebook.com": "u", "lm.facebook.com": "u"}
PARKED_MX = ("sedoparking.com", "parkingcrew.net", "above.com", "bodis.com")
MX_PROVIDERS = [  # MX host ends with -> provider name ("filter" = an email security gateway in front)
    ("google.com", "Google"), ("googlemail.com", "Google"), ("outlook.com", "Microsoft"), ("hotmail.com", "Microsoft"),
    ("zoho.com", "Zoho"), ("zoho.com.au", "Zoho"), ("zoho.eu", "Zoho"), ("yahoodns.net", "Yahoo"),
    ("icloud.com", "Apple iCloud"), ("secureserver.net", "GoDaddy"), ("messagingengine.com", "Fastmail"),
    ("protonmail.ch", "Proton"), ("mimecast.com", "Mimecast filter"), ("pphosted.com", "Proofpoint filter"),
    ("ppe-hosted.com", "Proofpoint filter"), ("barracudanetworks.com", "Barracuda filter"),
    ("messagelabs.com", "Symantec filter"), ("iphmx.com", "Cisco filter"), ("trendmicro.com", "Trend Micro filter"),
    ("trendmicro.com.au", "Trend Micro filter"), ("mailguard.com.au", "MailGuard filter"), ("sophos.com", "Sophos filter"),
    ("mailchannels.net", "MailChannels"), ("bigpond.com", "Telstra"), ("telstra.com", "Telstra"),
    ("optusnet.com.au", "Optus"), ("iinet.net.au", "iiNet"), ("tpg.com.au", "TPG"), ("xtra.co.nz", "Spark NZ"),
    ("emailsrvr.com", "Rackspace"), ("hostinger.com", "Hostinger"), ("crazydomains.com", "Crazy Domains"),
    ("netregistry.net", "Netregistry"), ("yandex.net", "Yandex"),
]

# words that say WHAT a business is, not WHICH one (a domain sharing only these is not a name match)
GENERIC = set("""
psychology psychologist psychologists counselling counseling counsellor health medical centre center clinic clinics care
cafe restaurant bar hotel motel plumbing plumber plumbers electrical electrician electricians dental dentist dentists
physio physiotherapy community solutions consulting consultants studio shop store salon beauty hair fitness gym school
church pharmacy chemist auto automotive cars car real estate property law lawyers legal accounting accountants
therapy therapies therapist wellness wellbeing mental practice family home house kitchen coffee pizza bakery florist
flowers garden gardens landscaping cleaning building builders construction removals transport travel tours photography
design marketing media digital web tech computer club association society foundation trust council library office
hospital surgery doctors doctor vet veterinary animal pet pets dog kids child children early learning education training
academy college university institute support disability aged living village sydney melbourne brisbane perth adelaide
canberra hobart darwin auckland wellington christchurch nelson west east north south central city street road park
beach bay hill valley river lake mountain island coast mall plaza shopping services service group australia
australian national international global local queanbeyan newcastle wollongong geelong
""".split())
STOP = set("the and of for a an pty ltd limited inc co company &".split())


# ------------------------------------------------------------------------------------------------ helpers
def site_host(website_url, domain, _depth=0):
    """host of the business website (www. removed), '' when it has none. A wrapped link (Outlook Safe Links,
    google.com/url?q=...) gives the host of the website inside it."""
    host = ""
    if website_url:
        u = website_url.strip()
        if "://" not in u:
            u = "http://" + u
        try:
            parsed = urlparse(u)
            host = (parsed.hostname or "").lower()
        except ValueError:
            host = ""
        for wrapper, param in REDIRECTORS.items():
            if _depth < 2 and (host == wrapper or host.endswith("." + wrapper)):
                inner = (parse_qs(parsed.query).get(param) or [""])[0]
                if inner.startswith("http"):
                    return site_host(inner, domain, _depth + 1)
    if not host and domain:
        host = domain.strip().lower()
    host = host.strip(".")
    return host[4:] if host.startswith("www.") else host


def own_site(website_url, domain):
    """the business's OWN website host, '' when it has none or only a page on a platform (Wix, Square, Facebook...)"""
    host = site_host(website_url, domain)
    if host in SUFFIXES and re.search(r"(^|\.)(gov|govt|edu)(\.|$)", host):
        return ""          # a whole government's site (nsw.gov.au) is not this business's own website
    return "" if host and org_domain(host) in PLATFORM_SITES else host


def org_domain(host):
    """the organisation part of a host: mail.abc.com.au -> abc.com.au, mnclhd.health.nsw.gov.au -> health.nsw.gov.au"""
    host = (host or "").lower().strip(".")
    parts = host.split(".")
    for i in range(len(parts)):              # longest known suffix first
        if ".".join(parts[i:]) in SUFFIXES:
            return ".".join(parts[i - 1:]) if i >= 1 else host
    return ".".join(parts[-2:])


def org_label(host):
    """the name part of the organisation domain: abc.com.au -> abc"""
    od = org_domain(host)
    return od.split(".")[0] if od else ""


def is_public(host):
    """a government / school / university domain: the same name under another state is another organisation"""
    rest = org_domain(host).split(".", 1)[-1]
    return bool(re.search(r"(^|\.)(gov|govt|edu|ac|school|sch|mil|police|nhs|health)(\.|$)", rest))


def _plain(s):
    """lower case, accents and apostrophes removed: "L'Épi" -> "lepi", "O’Brien" -> "obrien" """
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().replace("'", "").replace("\u2019", "")


def name_tokens(name):
    return [t for t in re.findall(r"[a-z0-9]+", _plain(name)) if t not in STOP]


def _piece(t, label):
    """the part of name word t that the label carries: t itself, or its first 5+ letters (physio = physiotherapy)"""
    if t in label:
        return t
    if len(t) >= 7:
        for k in range(len(t) - 1, 4, -1):
            if t[:k] in label:
                return t[:k]
    return ""


def _cover(label, pieces):
    mark = [False] * len(label)
    for p in pieces:
        i = label.find(p)
        while i >= 0:
            mark[i:i + len(p)] = [True] * len(p)
            i = label.find(p, i + 1)
    return sum(mark) / len(label) if label else 0.0


def name_hits(name, label):
    """the distinctive business-name words that `label` carries (not generic words like dental / canberra)"""
    label = re.sub(r"[^a-z0-9]", "", _plain(label))
    return {t for t in name_tokens(name) if len(t) >= 3 and t not in GENERIC and _piece(t, label)
            and (len(t) >= 4 or label.startswith(t) or label == t)}


def short_forms(name):
    """short forms of a business name: initials with and without the small words, and words + initials mixed:
    House of Travel -> hot; Nelson Women's Centre -> nelsonwc; University of Canberra High School Kaleen -> uchskaleen"""
    toks = name_tokens(name)
    out = set()
    for words in (toks, re.findall(r"[a-z0-9]+", _plain(name))):
        ini = "".join(t[0] for t in words if t[0].isalpha())
        if len(ini) >= 3:
            out.add(ini)
    for i in range(1, len(toks)):
        for v in ("".join(toks[:i]) + "".join(t[0] for t in toks[i:]), "".join(t[0] for t in toks[:i]) + "".join(toks[i:])):
            if len(v) >= 5:
                out.add(v)
    return out


def name_match(name, label, local=False):
    """how well `label` (a domain name part, or with local=True a free-mail local part) matches the business name:
    2 = clearly the same name, 1 = shares one distinctive word, 0 = no"""
    label = re.sub(r"[^a-z0-9]", "", _plain(label))
    toks = name_tokens(name)
    if len(label) < 3 or not toks:
        return 0
    level = 0
    acronym = "".join(t[0] for t in toks if t[0].isalpha())
    sig = [t for t in toks if len(t) >= 3]
    pieces = {t: _piece(t, label) for t in sig}
    hit = [t for t in sig if pieces[t]]
    distinct = [t for t in hit if t not in GENERIC and (len(t) >= 4 or label.startswith(t) or label == t)]
    if (len(acronym) >= 3 and (label == acronym or (label.startswith(acronym) and len(label) <= len(acronym) + 4))) \
            or label in short_forms(name):
        level = 2                                                       # anu = Australian National University
    elif sig and len(hit) == len(sig) and len(label) >= 8:
        level = 2                                                       # the whole name, even if all words are generic
    elif len(hit) >= 2 and len(label) >= 8 and _cover(label, [pieces[t] for t in hit]) >= 0.75:
        level = 2                                                       # made of name words: nzelectricalsolutions
    elif label in distinct or len(distinct) >= 2:
        level = 2                                                       # jax.com.au for JAX Tyres; helen.nourse
    elif distinct and len(hit) >= max(1, round(0.6 * len(sig))) and len(label) >= 5:
        level = 2
    elif distinct and any(len(t) >= 5 for t in distinct):
        level = 1
    if local and level == 2 and len(label) < 6:
        level = 1                                                       # john@gmail.com is not "John's Plumbing"
    return level


def brand_key(name):
    """first distinctive word of a business name ('headspace Penrith' -> 'headspace'): to tell branches of one
    organisation from unrelated businesses"""
    for t in name_tokens(name):
        if len(t) >= 3 and t not in GENERIC:
            return t
    return ""            # only generic words ("Canberra Dental"): the name says nothing about the organisation


def mx_provider(mx_hosts, email_domain):
    if not mx_hosts:
        return ""
    h = mx_hosts[0]
    if org_domain(h) == org_domain(email_domain):
        return "own server"
    for suf, label in MX_PROVIDERS:
        if h == suf or h.endswith("." + suf):
            return label
    return org_domain(h)


def is_parked(mx_hosts):
    return any(h == p or h.endswith("." + p) for h in mx_hosts for p in PARKED_MX)


# ------------------------------------------------------------------------------------------------ 1. clean + form
_LOCAL_RE = re.compile(r"^[a-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*$")
_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_TLD_RE = re.compile(r"^(?:[a-z]{2,24}|xn--[a-z0-9-]{2,59})$")
_EDGE = " \t\r\n\"'<>()[]{},;:`|\\/*!?^~"


def clean(raw):
    """(email, changed): lower case, 'mailto:', %20 and similar, quotes / brackets / trailing dots removed"""
    s = (raw or "").strip()
    t = s
    if t.lower().startswith("mailto:"):
        t = t[7:]
    t = t.split("?")[0]
    if "%" in t:
        t = unquote(t)
    t = t.replace("\u200b", "").replace("\u00a0", " ").strip()
    t = re.sub(r"^(?:u003[ce]|x3[ce]|&gt;|&lt;)", "", t, flags=re.I)
    t = t.strip(_EDGE).rstrip(".").strip(_EDGE).lower()
    return t, t != s.lower()


GLUE_TLDS = ("com", "net", "org", "edu", "gov", "info", "biz", "au", "nz", "uk", "us", "ca", "io", "co")
GLUE_WORDS = ("important", "contact", "phone", "call", "email", "mobile", "address", "follow", "facebook", "instagram",
              "website", "home", "office", "hours", "open", "monday", "tuesday", "wednesday", "thursday", "friday",
              "saturday", "sunday", "copyright", "privacy", "terms", "click", "here", "enquir", "booking", "book", "visit",
              "find", "location", "please", "thank", "http", "fax", "abn", "acn", "tel", "ph", "mob", "web", "www")


def glued_tld(tld):
    """'auimportant' -> 'au': page text stuck to the end of an address (name@site.com.auImportant). Real long endings
    (.community, .network, .auto) are not touched: only a known ending followed by a known page word counts."""
    for t in sorted(GLUE_TLDS, key=len, reverse=True):
        rest = tld[len(t):]
        if tld.startswith(t) and len(rest) >= 2 and any(rest.startswith(w) for w in GLUE_WORDS):
            return t
    return ""


def form(email):
    """(local, domain, code): code '' = fine, else bad_format / file_name / glued_text / typo_domain (+ the suggested
    domain). The email itself is never changed: a fix is only a suggestion."""
    if email.count("@") != 1:
        return "", "", "bad_format"
    local, domain = email.split("@")
    domain = domain.strip(".")
    if domain in TYPO:
        return local, TYPO[domain], "typo_domain"
    for bad, good in TLD_TYPO.items():
        if domain.endswith(bad) and len(domain) > len(bad) + 1:
            return local, domain[: -len(bad)] + good, "typo_domain"
    if not local or len(local) > 64 or not _LOCAL_RE.match(local):
        return local, domain, "bad_format"
    try:
        domain = domain.encode("idna").decode("ascii")
    except UnicodeError:
        return local, domain, "bad_format"
    labels = domain.split(".")
    if len(domain) > 253 or len(labels) < 2 or not all(_LABEL_RE.match(x) for x in labels):
        return local, domain, "bad_format"
    if labels[-1] in FILE_EXT:
        return local, domain, "file_name"
    g = glued_tld(labels[-1])
    if g:
        return local, ".".join(labels[:-1] + [g]), "glued_text"
    if not _TLD_RE.match(labels[-1]):
        return local, domain, "bad_format"
    return local, domain, ""


def person_in_local(nm, toks, flat):
    """a first or last name (3+ letters, not a role / generic word) in the local part: as a word (jane.s@), at the
    start (janes@), or, from 5 letters, anywhere (jsmithson@)"""
    nm = re.sub(r"[^a-z]", "", (nm or "").lower())
    if len(nm) < 3 or nm in ROLE or nm in GENERIC or nm in STOP:
        return False
    return nm in toks or flat.startswith(nm) or (len(nm) >= 5 and nm in flat)


def local_tokens(local):
    return [t for t in re.split(r"[._+\-0-9]+", local) if t]


def looks_random(local):
    core = re.sub(r"[._+\-]", "", local)
    if re.fullmatch(r"[a-f0-9]{16,}", core):
        return True
    digits = sum(c.isdigit() for c in core)
    letters = sum(c.isalpha() for c in core)
    if digits >= 8 and letters <= 2:
        return True
    if re.search(r"[bcdfghjklmnpqrstvwxz]{7,}", core):
        return True
    # letters and digits mixed (2+ switches) whose letters have no vowel at all: xq7zkw9p, k8tr2nx
    plain = re.sub(r"\d", "", core)
    return digits >= 2 and len(plain) >= 5 and not re.search(r"[aeiouy]", plain) and \
        len(re.findall(r"[a-z]\d+(?=[a-z])", core)) >= 2


def one_edit(a, b):
    """True when a and b differ by exactly ONE edit: a letter added, removed or changed, or two neighbouring letters
    swapped (gmial / gmail). Equal strings are not one edit apart."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    long, short = (a, b) if len(a) > len(b) else (b, a)
    i = next((k for k in range(len(short)) if long[k] != short[k]), len(short))
    return long[i + 1:] == short[i:]


def owned_variant(a, b):
    """two domains one edit apart that a business often owns both of, so not a typo: only a hyphen, a plural s or a digit
    at the end of the name differs (motorspares / motor-spares, connings / conning), or the name is short (ava / ama are
    two organisations). The same name with another ending (.co / .com) is not a variant: that stays a typo."""
    x, y = org_domain(a).split(".")[0], org_domain(b).split(".")[0]
    if x == y:
        return False
    return (min(len(x), len(y)) < NEAR_MIN_NAME or x.replace("-", "") == y.replace("-", "")
            or x.rstrip("0123456789") == y.rstrip("0123456789") or x + "s" == y or y + "s" == x)


# ------------------------------------------------------------------------------------------------ 2. facts of a pair
@dataclass
class Facts:
    raw: str
    email: str = ""
    changed: bool = False
    local: str = ""
    domain: str = ""
    hard: str = ""                 # hard-fail reason ('' = none)
    suggestion: str = ""
    kind: str = ""                 # role / personal / generic
    free: bool = False
    rel: str = ""                  # match / free / other / no_website
    name_level: int = 0
    site_match: bool = False       # the email carries the website's own name (blch@ for blch.act.edu.au)
    person: bool = False
    branch: bool = False
    random: bool = False
    sources: list = field(default_factory=list)
    shared_with: int = 0           # other businesses with the same email
    shared_brands: int = 0         # how many different organisations use it (this one included)
    share_rule: str = ""           # third_party / shared_unrelated / shared_other_domain / shared_owner / chain / ''
    families: list = field(default_factory=list)   # overture / google / website: where this email was seen
    contact_page: bool = False     # on a contact / about page (evidence)
    structured: bool = False       # in the site's JSON-LD (evidence)
    credit: bool = False           # in "site by / designed by / powered by" text (evidence)
    hosts: list = field(default_factory=list)      # websites the email was seen on (evidence)
    on_own_site: bool = False      # found on the business's own website (crawler / old site crawl / evidence)
    near: str = ""                 # near_site_domain / near_provider_domain ('' = none)


def source_family(label):
    """evidence label -> overture / google / website (cross-source agreement)"""
    return {"website": "website", "website_old": "google"}.get(label, "overture")


def analyse(raw, site, name, places=(), people=(), sources=(), evidence=()):
    """offline facts for one email of one business. site = website host; places = its suburb / city;
    people = [(first, last)] found on its website; sources = labels (see QUALITY); evidence = [{page_url, method,
    page_type, in_footer, credit}] from the crawler (email_evidence.py)"""
    f = Facts(raw=raw)
    f.email, f.changed = clean(raw)
    f.sources = sorted(set(sources))
    f.families = sorted({source_family(x) for x in f.sources})
    for ev in evidence:                  # one row per page (crawler) or one per site (table: + methods / page_types)
        types = set(ev.get("page_types") or [ev.get("page_type")])           # text in a footer has page type 'footer'
        f.contact_page = f.contact_page or bool(types & {"contact", "about"})
        f.structured = f.structured or ev.get("method") == "jsonld" or "jsonld" in (ev.get("methods") or ())
        f.credit = f.credit or bool(ev.get("credit"))
        h = urlparse(ev.get("page_url") or "").netloc.lower().removeprefix("www.")
        if h and h not in f.hosts:
            f.hosts.append(h)
    if site:                             # site = its own website ('' for none or a Facebook / Wix / link page)
        f.on_own_site = bool({"website", "website_old"} & set(f.sources)) or \
            any(org_domain(h) == org_domain(site) for h in f.hosts)
    f.local, f.domain, code = form(f.email)
    if code in ("typo_domain", "glued_text"):        # suggest the fix, keep the email exactly as it was found
        f.hard, f.suggestion = code, f"{f.local}@{f.domain}"
        f.domain = f.email.split("@")[-1]
        return f
    if code:
        f.hard = code
        return f
    f.email = f"{f.local}@{f.domain}"
    if f.email in THIRD_PARTY_EMAILS or f.domain in THIRD_PARTY_DOMAINS or org_domain(f.domain) in THIRD_PARTY_DOMAINS:
        f.hard = "third_party_known"
        return f
    # throw-away service; never the business's own website domain (a real business that happens to be on the list)
    if is_disposable(f.domain) and not (site and org_domain(f.domain) == org_domain(site)):
        f.hard = "disposable"
        return f
    f.free = f.domain in FREE
    site_label, elabel = (org_label(site) if site else ""), org_label(f.domain)
    good_label = len(site_label) >= 4 and site_label not in GENERIC
    if not site:
        f.rel = "free" if f.free else "no_website"
    elif f.free:
        f.rel = "free"
    elif (f.domain == site or f.domain.endswith("." + site) or site.endswith("." + f.domain)
          or org_domain(f.domain) == org_domain(site)
          or (good_label and elabel == site_label and not is_public(site) and not is_public(f.domain))):
        f.rel = "match"            # (also the same name with another ending: zambrero.com for zambrero.com.au)
    else:
        f.rel = "other"
    flat_local = re.sub(r"[^a-z0-9]", "", f.local)
    if f.domain in PLACEHOLDER_DOMAINS or f.local in PLACEHOLDER_LOCAL_ALWAYS or \
            (f.local in PLACEHOLDER_LOCAL_WEAK and f.rel != "match") or any(w in flat_local for w in PLACEHOLDER_IN_LOCAL):
        f.hard = "placeholder"
        return f
    toks = local_tokens(f.local)
    if f.local in NO_REPLY or (toks and "".join(toks[:2]) in NO_REPLY) or f.local.startswith(("noreply", "no-reply")):
        f.hard = "no_reply"
        return f
    # one edit away from its own website's domain, or from a big provider (not a free-mail domain itself): a typo?
    # (a business's own variants of its domain do not count: owned_variant)
    near_site = next((x for x in dict.fromkeys((site, org_domain(site))) if site and x and f.rel == "other"
                      and one_edit(f.domain, x) and not owned_variant(f.domain, x)), "")
    if near_site:
        f.near, f.suggestion = "near_site_domain", f"{f.local}@{near_site}"
    elif not f.free and f.rel != "match":
        near_big = next((x for x in BIG_PROVIDERS if one_edit(f.domain, x)), "")
        if near_big:
            f.near, f.suggestion = "near_provider_domain", f"{f.local}@{near_big}"
    if f.rel in ("other", "no_website"):
        # the domain, or name words split over both parts (andrew.leigh.mp@aph.gov.au for "Andrew Leigh MP")
        # or a short form of the name in the address: uchskaleen.information@ed.act.edu.au
        f.name_level = max(name_match(name, elabel), 2 if len(name_hits(name, f.local) | name_hits(name, elabel)) >= 2 else 0,
                           2 if any(len(t) >= 5 and t in short_forms(name) for t in toks) else 0)
    elif f.rel == "free":
        f.name_level = name_match(name, f.local, local=True)
    # the website's own name inside the email: info_blch@ed.act.edu.au (blch.act.edu.au), enquiries@stjohn.org.au
    # (stjohnact.com.au), devanaescapecanberra@gmail.com (devanaescape.com.au)
    if f.rel in ("other", "free") and good_label and f.name_level < 2:
        in_local = (site_label in toks and (f.rel == "other" or len(site_label) >= 5)) or \
            (len(site_label) >= 6 and site_label in flat_local)
        same_start = f.rel == "other" and min(len(elabel), len(site_label)) >= 5 and \
            (elabel.startswith(site_label) or site_label.startswith(elabel))
        if in_local or same_start:
            # a free address only borrows full trust from a website that fits the business name (else half):
            # devanaescapecanberra@gmail.com on "Sui Massage" with website devanaescape.com.au stays "partly"
            lvl = 2 if f.rel == "other" or name_match(name, site_label) >= 1 else 1
            if lvl > f.name_level:
                f.name_level, f.site_match = lvl, True
    flat = re.sub(r"[^a-z]", "", f.local)
    for first, last in people:
        if any(person_in_local(nm, toks, flat) for nm in (first, last)):
            f.person = True                      # named_match: a person found on that site
            break
    for p in places:
        p = re.sub(r"[^a-z]", "", (p or "").lower())
        if len(p) >= 4 and p in flat:
            f.branch = True
            break
    f.random = looks_random(f.local) and f.name_level == 0 and not f.person
    if f.local in ROLE or (toks and toks[0] in ROLE):
        f.kind = "role"
    elif f.person or (len(toks) == 2 and all(t.isalpha() for t in toks) and len(toks[1]) >= 2
                      and not any(t in ROLE or t in GENERIC for t in toks)):
        f.kind = "personal"
    else:
        f.kind = "generic"
    return f


def apply_sharing(pairs):
    """pairs: list of (Facts, business_id, site, name). Sets shared_with / shared_brands / share_rule: the same email
    on businesses of DIFFERENT organisations (different website, different name) is a third-party address."""
    by_email, hosts = {}, {}
    for f, bid, site, name in pairs:
        if f.email and not f.hard:
            by_email.setdefault(f.email, []).append((bid, org_domain(site) if site else "", brand_key(name)))
            hosts.setdefault(f.email, set()).update(org_domain(h) for h in f.hosts)
    groups = {}
    for em, users in by_email.items():
        bids = {u[0] for u in users}
        # organisations = groups of businesses linked by the same website domain or the same first name word
        parent = {}

        def find(x):
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for bid, od, bk in users:
            for key in ([f"d:{od}"] if od else []) + ([f"n:{bk}"] if bk else []):
                parent[find(f"b:{bid}")] = find(key)
        orgs = {find(f"b:{u[0]}") for u in users}
        # seen on many different websites (evidence) counts like many organisations
        groups[em] = (len(bids), max(len(orgs), len(hosts.get(em, ()))))
    for f, bid, site, name in pairs:
        if not f.email or f.hard or f.email not in groups:
            continue
        n_biz, n_org = groups[f.email]
        f.shared_with, f.shared_brands = n_biz - 1, n_org
        if n_biz < 2 and n_org < 3:
            continue
        if f.rel == "match":
            f.share_rule = "chain"
        elif f.name_level == 2:
            f.share_rule = "shared_owner"      # its own name is in the email: the other listings use its address
        elif n_org >= 3:
            f.share_rule = "third_party"
        elif n_org == 2:
            f.share_rule = "shared_unrelated"
        elif n_biz >= 3 and f.rel == "other":
            f.share_rule = "shared_other_domain"
        else:
            f.share_rule = "chain"


# ------------------------------------------------------------------------------------------------ 3. score
QUALITY = {"uberall": ("official_listing", 8), "birdeye": ("official_listing", 8), "alltheplaces": ("official_listing", 8),
           "website": ("found_on_website", 5), "website_old": ("found_on_website", 5), "meta": ("facebook_page", 3)}
SOURCE_REASON = {k: v[0] for k, v in QUALITY.items()}
DNS_HARD = {"nxdomain": "domain_not_found", "null_mx": "null_mx", "no_mail": "no_mail_server"}   # parked: risky (v4)
# mailbox check answers that say nothing about the mailbox -> status unknown with this reason (never invalid)
SMTP_UNKNOWN = {"unknown": "smtp_unknown", "no_connect": "smtp_no_connect", "blocked": "smtp_ip_blocked",
                "not_probed": "smtp_not_probed"}


def match(f, business=True):
    """(match_score 0-100, business_match, reasons): how well the email fits the business it was found on (rules v6: a
    number of its own, the mailbox score does not use it). business_match: high (MATCH_HIGH+) | medium (MATCH_MEDIUM+)
    | low. business=False (an email on its own): (0, '', [])."""
    if not business:
        return 0, "", []
    why, fit = [], 0
    if f.rel == "match":
        fit = 30; why.append("domain_match")
    elif f.rel == "free":
        fit = {2: 22, 1: 10}.get(f.name_level, 0)     # free mail on its own: 0, never a minus
        why += {2: ["free_name_match"], 1: ["free_name_partial"]}.get(f.name_level, []) + ["free_email"]
    elif f.name_level == 2:
        fit = 22; why.append("site_name_match" if f.site_match else "name_match")
    elif f.name_level == 1:
        fit = 10; why.append("name_partial")
    elif f.rel == "no_website":
        why.append("no_website")
    else:
        fit = -10; why.append("other_domain")
    if f.person:
        fit += 15; why.append("named_match")
    pts = MATCH_START + fit                          # named_match always counts (+15 on top)
    if f.branch:
        pts += 3; why.append("branch_match")
    ev = 0
    for lab in f.sources:
        if lab == "website_old" and f.rel == "other":
            continue      # the old Google-scraper crawl kept every address on the page (partners, font makers): no +5
        if lab in QUALITY and QUALITY[lab][0] not in why:
            why.append(QUALITY[lab][0]); ev += QUALITY[lab][1]
    if f.contact_page:
        ev += 5; why.append("contact_page")
    if f.structured:
        ev += 3; why.append("structured_data")
    ev = min(ev, 12)
    if len(f.families) >= 3:
        ev += 15; why.append("all_sources_agree")
    elif len(f.families) == 2:
        ev += 10; why.append("sources_agree")
    pts += min(ev, 20)
    shared = {"third_party": -50, "shared_unrelated": 0 if f.rel == "other" else -10,
              "shared_other_domain": -15}.get(f.share_rule, 0)
    if f.share_rule:
        why.append({"third_party": "third_party_shared"}.get(f.share_rule, f.share_rule))
    if f.credit and f.rel != "match" and f.name_level < 2:      # its own name in the email: not a designer
        shared = min(shared, -40); why.append("footer_credit")
    pts += shared                                    # the worst sharing signal counts once
    if f.near == "near_site_domain":
        pts -= NEAR_PENALTY                          # probably a typo of its own domain (score() adds the reason)
    pts = max(0, min(100, pts))
    if f.free and not f.on_own_site and pts > FREE_OFF_SITE_MAX:
        pts = FREE_OFF_SITE_MAX; why.append("free_not_on_site")     # only listings show it: not proven to be theirs
    return pts, ("high" if pts >= MATCH_HIGH else "medium" if pts >= MATCH_MEDIUM else "low"), why


def match_for(f, status, business=True):
    """match() of a usable email; an invalid or suppressed one is not compared with the business: (0, '', [])"""
    return (0, "", []) if status in ("invalid", "suppressed") else match(f, business)


def catch_all_level(f):
    """an accept-all server says yes to every address, so only other signs tell whether THIS mailbox is real:
    catch_all_likely_good | catch_all_unsure | catch_all_likely_bad (see the module text)"""
    if f.near:
        return "catch_all_likely_bad"            # one letter off its own website / a big provider: probably a typo
    if f.on_own_site or f.contact_page or f.structured or len(f.families) >= 2 or f.person:
        return "catch_all_likely_good"           # the owner published it, or it carries a person's name from the site
    if f.random:
        return "catch_all_likely_bad"            # xk7qz9@ and nobody published it
    if f.kind == "role":
        return "catch_all_likely_good"           # info@ / sales@ on a business domain nearly always exist
    return "catch_all_unsure"


def score(f, dns=None, smtp="", business=True, published=True, events=()):
    """(status, score, reasons), rules v6 (see the module text): score = how sure we are that the MAILBOX exists.
    dns = {'status': ok | no_mx | null_mx | nxdomain | no_mail | parked | unreachable | error | servfail,
    'catch_all': normal | catch_all | unknown | ''} or None (not asked yet). smtp = our own mailbox check: accepted |
    catch_all (accepted by a server that says yes to every address) | rejected | unknown (no clear answer) |
    no_connect (no mail server reached) | blocked (the server refused our checker: says nothing about the mailbox) |
    not_probed (not asked from this IP) | '' (not tested). business = compared with a company: the reasons of match()
    are added (its numbers come from match()). published: no effect since v6 (kept for the callers).
    events = the email_events of this address (sent / hard_bounce / soft_bounce / complaint / unsubscribed /
    do_not_contact)."""
    extra = ["fixed_format"] if f.changed else []
    stop = [e for e in SUPPRESS_EVENTS if e in events]
    if stop:                                     # unsubscribed / complained / do-not-contact list: never used again
        return "suppressed", 0, stop + extra
    if f.hard == "no_reply":                     # a no-reply address: nobody reads it, do not contact (not invalid)
        return "suppressed", 0, ["no_reply"] + extra
    hard = f.hard or ("hard_bounce" if "hard_bounce" in events else "") or \
        (DNS_HARD.get(dns["status"], "") if dns else "") or ("mailbox_not_found" if smtp == "rejected" else "")
    if hard:
        return "invalid", 0, [hard] + extra
    why = match(f, business)[2]
    pts = POINTS["format"] + POINTS["blocklist"]
    if f.near:                                   # one edit away from its own website / a big provider: a typo?
        why.append(f.near)
    else:
        pts += POINTS["spelling"]
    if f.free and "free_email" not in why:       # flags: shown, no points
        why.append("free_email")
    if f.kind == "role":
        why.append("role")
    if f.random:
        why.append("random_looking")
    st = dns["status"] if dns else None
    if st is None:
        return "unknown", pts, why + ["dns_not_checked"] + extra
    if st not in ("ok", "no_mx"):                # parked / unreachable: risky; timeout / server failure: unknown
        why.append({"parked": "parked_domain", "unreachable": "unreachable_domain"}.get(st, "dns_failed"))
        return ("risky" if st in ("parked", "unreachable") else "unknown"), pts, why + extra
    pts += POINTS["domain"] + (POINTS["mail_server"] if st == "ok" else NO_MX_POINTS)
    why.append("mx_ok" if st == "ok" else "no_mx")
    if smtp in ("accepted", "catch_all", "unknown"):
        pts += POINTS["smtp"]                    # the mail server answered our check
    if smtp == "accepted":
        pts += POINTS["mailbox"]; why.append("mailbox_ok")
        if (dns.get("catch_all") or "") == "normal":
            pts += POINTS["catch_all"]           # a made-up address on this domain was refused: the yes means something
        else:
            why.append("catch_all_unclear")
        status = "verified"
    elif smtp == "catch_all":
        level = catch_all_level(f)
        pts = max(0, pts + ACCEPT_ALL_POINTS + CATCH_ALL_LEVELS[level]); why += ["accept_all", level]; status = "risky"
    elif smtp in SMTP_UNKNOWN:
        why.append(SMTP_UNKNOWN[smtp]); status = "unknown"   # no answer about the mailbox: never invalid
    else:
        why.append("mailbox_not_checked"); status = "unverified"
    return status, pts, why + extra


def do_not_contact(status, reasons):
    """never send to this address: suppressed (no-reply, unsubscribed, complaint, do-not-contact list) or a hard bounce"""
    return status == "suppressed" or "hard_bounce" in (reasons or ())


STATUS_RANK = {"verified": 5, "unverified": 4, "likely_good": 4, "deliverable_unverified": 4, "valid": 4, "unknown": 3,
               "risky": 2, "invalid": 1, "suppressed": 0}


def best(results):
    """results: [(email, status, score, is_primary[, match_score])] of one business -> the one to show first: the
    best status, then the best fit to the business, then the higher score, then the main email"""
    return max(results, key=lambda r: (STATUS_RANK.get(r[1], 0), r[4] if len(r) > 4 else 0, r[2], r[3])) if results else None


# ------------------------------------------------------------------------------------------------ plain words
# the website shows the same words (web/lib/emailCheck.ts): change both together
REASON_TEXT = {
    # must-pass fails, do not contact, parked domain
    "bad_format": "not a valid email address", "file_name": "a file name, not an email (logo@2x.png)",
    "glued_text": "page text stuck to the end of the address (name@site.com.auImportant): fix suggested",
    "typo_domain": "typo in the domain: fix suggested, the email is not changed", "third_party_known": "known third-party address (font maker, web host, tool)",
    "disposable": "throw-away email service", "placeholder": "placeholder from a website template (example@, your@)",
    "no_reply": "no-reply address: do not contact", "domain_not_found": "domain does not exist",
    "null_mx": "domain says it takes no email", "no_mail_server": "domain has no mail server",
    "parked_domain": "parked / for-sale domain: risky (mail goes to a parking company)",
    "do_not_contact": "on the do-not-contact list: never email it",
    "dns_broken": "the domain's DNS is broken (its name servers fail): mail cannot arrive until it is fixed", "mailbox_not_found": "mailbox does not exist (mail server said no)",
    "hard_bounce": "an email to it bounced hard (mailbox does not exist): never use it",
    "unsubscribed": "unsubscribed: never email it again", "complaint": "marked an email as spam: never email it again",
    # business link
    "domain_match": "same domain as the business website", "name_match": "email carries the business name",
    "name_partial": "email carries part of the business name", "site_name_match": "email carries the business website's name", "free_email": "free email (Gmail, Outlook, Bigpond...): shown, no points lost",
    "free_name_match": "free email with the business name in it", "free_name_partial": "free email with part of the business name",
    "no_website": "business has no website to compare with", "other_domain": "domain is not the business website",
    # evidence
    "official_listing": "from a listing the business manages (Uberall, Birdeye, AllThePlaces)",
    "found_on_website": "found on the business website", "facebook_page": "from the business Facebook page",
    "two_sources": "found by 2 or more sources", "person_match": "matches a person at the business",
    "named_match": "carries the first or last name of a person found on that site",
    "sources_agree": "the same email in 2 of Overture / Google / the website",
    "all_sources_agree": "the same email in Overture, Google and the website",
    "contact_page": "found on the site's contact / about page", "structured_data": "in the site's structured data (JSON-LD)",
    "footer_credit": "in 'site by / designed by / powered by' text: the web designer's address",
    "branch_match": "carries the branch / suburb name", "random_looking": "looks random or auto-made: shown, no points lost",
    "role": "role address (info@, admin@, reception@): shown, no points lost",
    # shared
    "third_party_shared": "same email on 3+ unrelated businesses (designer, agency, booking tool)",
    "shared_unrelated": "also used by an unrelated business", "shared_other_domain": "shared by many listings on a domain that is not theirs",
    "chain": "shared by branches of the same organisation",
    "shared_owner": "also on other listings, but this business carries its name",
    # DNS / mailbox
    "mx_ok": "domain has a mail server", "no_mx": "domain has no mail server record (MX): mail may bounce",
    "dns_not_checked": "domain not checked yet",
    "dns_failed": "DNS gave no answer (timeout or server failure): not a 'no', asked again after 12 hours",
    "unreachable_domain": "domain gave no DNS answer on 5 runs in a row over 14+ days: risky (never invalid), asked again every 30 days",
    "mailbox_ok": "the mail server accepted this mailbox (our own check, no email sent)",
    "accept_all": "mail server says yes to every address: the mailbox cannot be confirmed",
    "catch_all_likely_good": "accept-all server, likely real: published by the business, a person's name or a role address",
    "catch_all_unsure": "accept-all server, unsure: no sign either way",
    "catch_all_likely_bad": "accept-all server, likely not real: random-looking or a typo-like domain",
    "catch_all_unclear": "mailbox accepted; the test with a made-up address gave no clear answer",
    "smtp_unknown": "mail server gave no clear answer (busy, greylisting or blocked us): asked again later",
    "smtp_no_connect": "mail server did not answer: try again later",
    "smtp_ip_blocked": "mail server blocked our IP: mailbox not tested",
    "smtp_not_probed": "mailbox not tested: our checker did not ask this mail server (paused or not reachable)",
    "fixed_format": "cleaned (spaces, mailto:, dots removed)",
    "mailbox_not_checked": "the domain takes mail, but the mailbox itself was not tested: it may not exist",
    "unpublished": "typed or uploaded, no source shows it (old rules)",
    "free_not_on_site": "free email (gmail etc.) not found on the business's own website, only in listings: business match at most medium",
    "near_site_domain": "domain is one letter away from the business website's domain: probably a typo (fix suggested)",
    "near_provider_domain": "domain is one letter away from a big email provider (gmail.com, outlook.com...): probably a typo (fix suggested)",
}
SOURCE_TEXT = {
    "meta": "Facebook page (Overture)", "foursquare": "Foursquare (Overture)", "alltheplaces": "AllThePlaces (Overture)",
    "uberall": "Uberall (Overture)", "birdeye": "Birdeye (Overture)", "renderseo": "RenderSEO (Overture)",
    "overture": "Overture", "website_old": "business website (Google scraper)", "website": "business website (crawler)",
}


def explain(reasons):
    return "; ".join(REASON_TEXT.get(r, r) for r in reasons)


HARD = ("bad_format", "file_name", "glued_text", "typo_domain", "third_party_known", "disposable", "placeholder",
        "domain_not_found", "null_mx", "no_mail_server", "mailbox_not_found", "hard_bounce")
_WORST = ("do_not_contact", "unsubscribed", "complaint", "no_reply", "accept_all", "parked_domain", "third_party_shared",
          "footer_credit", "near_site_domain", "near_provider_domain", "unreachable_domain", "free_not_on_site",
          "dns_broken", "no_mx", "shared_unrelated", "shared_other_domain", "other_domain", "dns_failed",
          "dns_not_checked", "smtp_ip_blocked", "smtp_no_connect", "smtp_unknown", "smtp_not_probed", "random_looking",
          "unpublished", "no_website", "free_email", "role")
_NEUTRAL = ("free_email", "no_website", "random_looking", "role")     # shown, but they cost no points
_GOOD = ("mailbox_ok", "domain_match", "name_match", "site_name_match", "free_name_match", "named_match",
         "all_sources_agree", "official_listing", "sources_agree", "contact_page", "found_on_website", "name_partial",
         "free_name_partial", "person_match", "two_sources", "structured_data", "facebook_page", "branch_match")
_FIRST = {"verified": ("mailbox_ok",), "risky": ("catch_all_likely_bad", "catch_all_unsure", "catch_all_likely_good",
                                                  "accept_all", "parked_domain", "unreachable_domain"),
          "unknown": ("dns_failed", "dns_not_checked", "smtp_ip_blocked", "smtp_no_connect", "smtp_unknown",
                      "smtp_not_probed")}


def main_reason(reasons, status="", business=True):
    """the one reason to show first: the hard fail or the do-not-contact reason; verified: the mailbox; risky / unknown:
    why; unverified: a real minus, else (a company's email) its strongest fit to the business, else (an email on its
    own, business=False) 'mailbox not checked'"""
    if not reasons:
        return ""
    if reasons[0] in HARD or reasons[0] in DNC_REASONS:
        return reasons[0]
    first = next((r for r in _FIRST.get(status, ()) if r in reasons), None)
    if first:
        return first
    minus = next((r for r in _WORST if r in reasons and r not in _NEUTRAL), None)
    if status in ("unverified",) + OLD_STATUSES:
        if minus:
            return minus
        if not business:
            return "mailbox_not_checked" if "mailbox_not_checked" in reasons else reasons[0]
        return next((r for r in _GOOD + _NEUTRAL if r in reasons), reasons[0])
    return minus or next((r for r in _WORST if r in reasons), reasons[0])


# ------------------------------------------------------------------------------------------------ steps
# Every email goes through these steps, in this order. The website shows each one as passed / warning / failed, with
# its points (web/lib/emailSteps.ts has the same rules: change both together). A fail in the first 7 = invalid (the
# steps after it are "not reached"); catch_all only adds points; looks_real is shown without points; business and
# shared make up the separate business match.
STEPS = ("format", "spelling", "blocklist", "domain", "mail_server", "smtp", "mailbox", "catch_all", "looks_real",
         "business", "shared")
STEP_STATES = ("pass", "warn", "fail", "unknown", "skip", "off", "wait")
STEP_OF_HARD = {"bad_format": "format", "file_name": "format", "glued_text": "format", "typo_domain": "spelling",
                "third_party_known": "blocklist", "disposable": "blocklist", "placeholder": "blocklist",
                "domain_not_found": "domain", "null_mx": "mail_server", "no_mail_server": "mail_server",
                "mailbox_not_found": "mailbox", "hard_bounce": "mailbox"}
_BIZ_PASS = {"domain_match", "name_match", "site_name_match", "free_name_match", "named_match"}
_BIZ_WARN = {"name_partial", "free_name_partial", "other_domain", "no_website", "free_email"}
_SMTP_TALKED = {"mailbox_ok", "accept_all", "smtp_unknown", "catch_all_unclear", "mailbox_not_found"}
_SMTP_NO_TALK = {"smtp_no_connect", "smtp_ip_blocked", "smtp_not_probed"}     # step 6 unknown: no answer about the mailbox


def steps(reasons, business=True):
    """{step: state} of one checked email. business = it was compared with a company (False: a typed / uploaded email
    on its own). states: pass | warn | fail | unknown (lookup failed) | skip (not reached: an earlier step failed) |
    off (not tested) | wait (domain not looked up yet)"""
    reasons = list(reasons or ())
    r = set(reasons)
    if reasons and reasons[0] in DNC_REASONS:         # suppressed (do not contact): nothing is checked any more
        return {s: "skip" for s in STEPS}
    at = STEP_OF_HARD.get(reasons[0], "") if reasons else ""
    out, reached = {}, True
    for s in STEPS:
        if not reached:
            out[s] = "skip"
        elif s == at:
            out[s], reached = "fail", False
        else:
            out[s] = _step_state(s, r, business, bool(at))
    return out


def _step_state(s, r, business, hard_later):
    if s == "spelling":                               # a hard fail is handled in steps(); a near-miss domain warns
        return "warn" if r & {"near_site_domain", "near_provider_domain"} else "pass"
    if s in ("format", "blocklist"):
        return "pass"                                 # these fail only as a hard fail (handled in steps())
    if s == "domain":
        return ("warn" if r & {"parked_domain", "unreachable_domain"} else "pass" if hard_later or r & {"mx_ok", "no_mx"}
                else "fail" if "dns_broken" in r else "unknown" if "dns_failed" in r else "wait")
    if s == "mail_server":
        return ("warn" if "parked_domain" in r else "pass" if hard_later or "mx_ok" in r else "warn" if "no_mx" in r
                else "skip" if "dns_broken" in r else "unknown" if r & {"dns_failed", "unreachable_domain"} else "wait")
    if s == "smtp":
        return "pass" if r & _SMTP_TALKED else "unknown" if r & _SMTP_NO_TALK else "off"
    if s == "mailbox":
        return ("pass" if "mailbox_ok" in r else "warn" if "accept_all" in r
                else "unknown" if r & ({"smtp_unknown"} | _SMTP_NO_TALK) else "off")
    if s == "catch_all":
        return ("unknown" if "catch_all_unclear" in r else "pass" if "mailbox_ok" in r else "warn" if "accept_all" in r
                else "off")
    if s == "looks_real":
        return "warn" if "random_looking" in r else "pass"
    if not business:
        return "off"
    if s == "business":
        return "warn" if r & {"free_not_on_site", "near_site_domain"} else "pass" if r & _BIZ_PASS else "warn" if r & _BIZ_WARN else "pass"
    return ("fail" if r & {"third_party_shared", "footer_credit"} else "warn" if r & {"shared_unrelated", "shared_other_domain"}
            else "pass")                              # shared


def step_tally(results):
    """results: [(reasons, business)] -> {step: {state: count}} (only counts above 0), for the website's step view"""
    tally = {s: {} for s in STEPS}
    for reasons, business in results:
        for s, st in steps(reasons, business).items():
            tally[s][st] = tally[s].get(st, 0) + 1
    return tally
