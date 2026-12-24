# Email check (rules v3)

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
| **invalid** | Do not use: not an email, a file name, glued text, a template / no-reply / throw-away address, a typo in the domain, a domain that does not exist, takes no mail or is parked, or an email to it bounced hard. |
| **suppressed** | Unsubscribed, or marked an email as spam (`email_events`): never email it again, whatever the checks say. Left out of the Companies CSV. |

Nothing is ever called "verified": the mailbox is not tested (no SMTP, port 25 is blocked here).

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
- **Email events** (rules v3, `email_events`): hard bounce = invalid (score 2); unsubscribed / complaint = suppressed.
  Nothing here sends email.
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
