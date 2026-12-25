# Email check (rules v5)

How BusinessEnrich judges a collected email address. Code: `engine/email_rules.py` (rules), `engine/email_validate.py`
(runs them, saves results), `engine/email_evidence.py` (where the crawler found an email). Tests:
`engine/email_rules_test.py`, `engine/email_cases_test.py`. Every rule in detail: `docs/EMAIL_VALIDATION_LOGIC.md`.

## What each status means

| status | meaning |
|---|---|
| **likely_good** (score 70+) | Format, domain and mail server are fine, and the address fits the business. **The mailbox itself is not tested**: the website says "mailbox untested" and the CSV has `mailbox_tested` = false until a mailbox check says accepted. |
| **deliverable_unverified** (50-69) | The domain takes mail, but there is little proof that the address is this business's. |
| **risky** (below 50) | Probably not this business's own address (someone else's, shared, random-looking, or a domain that never answers). |
| **unknown** | DNS gave no answer yet (timeout or server failure). Never "invalid": it is asked again after 12 hours. Its score is **provisional**. |
| **invalid** | Do not use: not an email, a file name, glued text, a template / throw-away address, a typo in the domain, a domain that does not exist or takes no mail (null MX), the mailbox check said the mailbox does not exist, or an email to it bounced hard. |
| **suppressed** = **Do not contact** | A no-reply address (noreply@, donotreply@ ...), unsubscribed, marked an email as spam, or on the do-not-contact list (`email_events`): never email it, whatever the checks say. |

Every row has a main **reason** (`email_checks.reason`, `email_best.reason`: domain_match, no_mx, typo_domain,
disposable, parked_domain, no_reply ...) and a **do_not_contact** flag (true for "do not contact" and for a hard bounce).
Do-not-contact addresses are left out of the Companies CSV.

## Mailbox check (rules v4)

- **QuickEmailVerification API** (`engine/email_qev.py`): after the free checks, a saved run queues only the
  likely_good and deliverable_unverified emails (higher score first, the main email +20) in `email_api_checks`, and
  asks the API about at most `EMAIL_QEV_DAILY` (default 100) a UTC day; the rest waits. Answers are cached 180 days
  (unknown: asked again after 7 days). Calls per day: `email_api_usage`.
  valid = mailbox_ok (+15, lifts the free-mail / typed limits) | valid + accept_all = catch_all (-5, the limits stay) |
  invalid = status invalid (mailbox_not_found) | unknown or error = the old status stays.
  Settings in `engine/.env`: `EMAIL_QEV_KEY` (secret), `EMAIL_QEV=on|off`, `EMAIL_QEV_DAILY=100`.
  Commands: `python engine/email_qev.py --check | --test EMAIL (free sandbox) | --run`.
- **Own SMTP + catch-all check** (`engine/email_smtp.py`): a separate module, **OFF by default**, for a future server
  with port 25 open: `EMAIL_SMTP_CHECK=on` + `EMAIL_CHECK_HELO` / `EMAIL_CHECK_FROM` in `engine/.env`, then
  `python engine/email_validate.py --apply --level smtp`.
- **Bounces and do-not-contact**: `python engine/email_event.py add EMAIL hard_bounce|do_not_contact [--apply]`
  or `import FILE.csv` (columns email,event[,note][,event_at]). The next email check applies them.

## Rules worth knowing

- **Free mail** (gmail, outlook, hotmail, yahoo...): never loses points by itself, but can be **likely_good only if it was
  found on the business's own website** (the crawler, or the old Google scraper's site crawl; a Facebook / Wix / link
  page does not count). Seen only in listings (Overture, Facebook) = at most deliverable_unverified (69).
- **A mailbox result "accepted"** (for example from a paid verification service, saved in `email_checks.smtp_result`)
  lifts that limit: such a free-mail address may then become likely_good. The same holds for typed / uploaded emails.
- **Typed or uploaded** emails (nobody published them): at most deliverable_unverified (69).
- **Spelling**: a typo (`gmial.com`) or glued text (`.com.auimportant`) gets a suggested fix; the email itself is never changed.
- **One letter away** (rules v3): a domain one letter away from the business website's domain or from a big provider
  (`bigpnd.com`) = -25 and a suggested fix, never invalid. Not for versions of its own domain a business often owns
  (only a hyphen, a plural s or a digit at the end differs, or a name under 5 letters).
- **Old Google scraper's site crawl** (`website_old`, rules v3): +5 like the crawler, except for another organisation's
  domain (that old crawl kept every address on the page).
- **Email events** (`email_events`): hard bounce = invalid (score 2) and do not contact; unsubscribed / complaint /
  do_not_contact = suppressed (do not contact). Nothing here sends email.
- **Parked / for-sale domain** (rules v4): risky (score at most 49), never invalid.
- **Throw-away / temp mail** (rules v5): the curated community list in `engine/lists/disposable_domains.txt` (12,700+
  domains, CC0; update with `python engine/disposable_update.py --apply`) plus the API's `disposable` flag = invalid.
  The business's own website domain is never called disposable.
- **No-reply address** (rules v4): do not contact (status suppressed), not invalid.
- **Role address** (info@, sales@, reception@): flagged with the reason `role`, never a minus, never rejected.
- **Person's name**: the first or last name of a person found on that website in the address = +15 (named_match).
- **Sources agree**: the same email in 2 of Overture / Google / the website = +10, in all 3 = +15.
- **Shared**: the same email on 3+ unrelated businesses or websites = -50; right after "site by / designed by /
  powered by" text = -40 (the web designer's address).
- **DNS**: NXDOMAIN (does not exist) = invalid. No MX but an A / AAAA address = warning (RFC 5321 section 5.1). Null MX = invalid (RFC 7505).
- **Unreachable domain**: no DNS answer on 5 runs in a row over at least 14 days = `unreachable_domain`: status risky
  (never invalid), asked again only every 30 days. The streak is stored in `email_domains.dns_fail_runs` /
  `dns_fail_since` (and in the local cache `engine/state/email_dns_cache.json`).
- **Daily refresh** (rules v3): once a day the email checker asks DNS again for domains older than 30 days (at most
  1,500 a day) and for no-answer domains. Switch it off: put `EMAIL_DAILY_REFRESH=off` in `engine/.env` and restart
  the email checker.

## Where things are stored

| table | what |
|---|---|
| `email_checks` | one row per business + email: status, score, reasons, sources, shared_with / shared_brands, checked_at, previous status |
| `email_best` | one row per business: its best email and status, and how many of its emails are likely good (`likely_good_count`, called `valid_emails` before email_check_6.sql) |
| `email_domains` | one row per domain: DNS answer, MX hosts, no-answer streak |
| `email_evidence` | one row per business + email found by the crawler: best page URL, page type, how (mailto / text / JSON-LD), every way and page type, pages seen, footer / designer-credit flags, first and last seen |
| `email_verify_items` | typed / pasted / uploaded emails checked from Admin > Email check |
| `email_events` | (email_check_5.sql) one row per event of an address: sent, hard_bounce, soft_bounce, complaint, unsubscribed. Add-only |
