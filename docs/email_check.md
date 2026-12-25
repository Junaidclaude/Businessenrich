# Email check (rules v6)

How BusinessEnrich judges a collected email address. Code: `engine/email_rules.py` (rules), `engine/email_validate.py`
(runs them, saves results), `engine/email_smtp.py` (our own mailbox check), `engine/email_evidence.py` (where the
crawler found an email). Tests: `engine/email_rules_test.py`, `engine/email_cases_test.py`. Every rule in detail:
`docs/EMAIL_VALIDATION_LOGIC.md`. The website shows the same rules (`web/lib/emailCheck.ts`, `web/lib/emailSteps.ts`).

Every email gets **two numbers**:

1. **score** 0-100: how sure we are that the **mailbox exists**. Each test adds only what it proves.
2. **business match** high / medium / low (`match_score` 0-100): how well the email fits the company it was found
   on. It never changes the score or the status.

## Score: points per test

| test | points |
|---|---|
| 1 format (a real address, not a file name or page text) | 5 |
| 2 spelling (no typo in the domain; one letter away from the website / a big provider = 0 and a warning) | 5 |
| 3 blocklists (not a throw-away service, a template address or a known tool / web-host address) | 5 |
| 4 domain exists | 5 |
| 5 mail server: an MX record (only an A / AAAA address = 5) | 10 |
| 6 our mail server check got an answer (SMTP) | 10 |
| 7 the mail server accepted this mailbox (a server that says yes to every address = 10) | 50 |
| 8 a made-up address on the same domain was refused (so the yes means something) | 10 |

DNS alone gives at most **30**, so an email is never called verified without a mailbox test.
Steps 6-8 need our own mailbox check, which is **off** until it runs on a server with port 25 open (below).

Flags, shown with **0 points**: role address (info@, sales@), free mail (gmail...), looks random (xk7qz9@).

## What each status means

| status | meaning | score |
|---|---|---|
| **verified** | the domain's mail server accepted this exact mailbox | 80-100 |
| **unverified** | format, domain and mail server are fine, but the mailbox was **not tested**: it may not exist | up to 30 |
| **risky** | the server says yes to every address (accept-all), or the domain is parked / for sale, or it gave no DNS answer on 5 runs over 14+ days | |
| **unknown** | no clear answer yet: DNS timeout / server failure, or the mail server gave no clear answer or could not be reached. Asked again later. The score is **provisional** | |
| **invalid** | do not use: not an email, a file name, glued text, a typo in the domain (a fix is suggested, the email is never changed), a throw-away / template / known third-party address, a domain that does not exist or takes no mail, the mail server said the mailbox does not exist, or an email to it bounced hard | 0 |
| **suppressed** = **Do not contact** | a no-reply address, unsubscribed, a spam complaint, or on the do-not-contact list (`email_events`): never email it, whatever the checks say | 0 |

A verified email scores 100 when every test passed: 90 when the made-up-address test gave no clear answer, 95 for a
near-miss domain or a domain with no MX record.

Old statuses (`likely_good`, `deliverable_unverified`, `valid`) come from rules v1-v5. They stay readable in old
verify-job results; the next check gives the new ones.

Every row has a main **reason** (`email_checks.reason`, `email_best.reason`: domain_match, no_mx, typo_domain,
disposable, parked_domain, no_reply ...) and a **do_not_contact** flag (true for "do not contact" and for a hard bounce).
Do-not-contact addresses are left out of the Companies CSV.

## Business match

Only for an email of a company (a typed email without a company or website has none), and not for invalid or
do-not-contact emails. Start **55**, then:

| | points |
|---|---|
| same domain as the company website | +30 |
| company / website name in the email (part of it) | +22 (+10) |
| free mail with the company name (part of it) | +22 (+10) |
| free mail on its own, or no website to compare | 0 |
| some other domain | -10 |
| first or last name of a person found on that website | +15 |
| suburb / city name in the email | +3 |
| evidence: listing the company manages +8, on its website +5, Facebook page +3, contact / about page +5, structured data +3 (these at most +12); the same email in 2 sources +10, in 3 +15 | at most +20 |
| shared (the worst one counts): on 3+ unrelated companies -50, after "site by / designed by" -40, on 2 unrelated companies -10, many listings on a domain not theirs -15 | |
| one letter away from its own website's domain | -25 |
| free mail not found on the company's **own** website (only in listings) | at most 69 |

**high** 70+ · **medium** 50-69 · **low** below 50.

## Which email is shown for a company

`email_best`: the best status first (verified, unverified, unknown, risky, invalid, do not contact), then the best
business match, then the higher score, then the main email.

## Mailbox check (steps 6-8)

- **Own SMTP + accept-all check** (`engine/email_smtp.py`): the only mailbox test. It asks the domain's mail server
  "would you take mail for this address?" and stops there: no email is sent. One made-up address per domain shows
  servers that say yes to everything. **OFF by default**: it needs outgoing port 25 and an honest identity on a domain
  you own: `EMAIL_SMTP_CHECK=on` + `EMAIL_CHECK_HELO` / `EMAIL_CHECK_FROM` in `engine/.env`, then
  `python engine/email_validate.py --apply --level smtp`. Home networks and VPNs often block port 25
  (`python engine/email_validate.py --check` tests it). With it on, what you verify on the website (an email, a list,
  chosen companies) is asked; the automatic 5-minute check and full checks ask too only with `EMAIL_SMTP_BULK=on`
  (for a server, not a home connection).
- Answers: accepted = verified | accepted by an accept-all server = risky | rejected (a clear "no such mailbox":
  5.1.1, 5.1.10, 5.4.1 ...) = invalid | a policy block (5.7.x), a full mailbox (5.2.2), no clear answer or no
  connection = unknown, asked again after 6 hours. Other answers are kept 30 days.
- **Bounces and do-not-contact**: `python engine/email_event.py add EMAIL hard_bounce|do_not_contact [--apply]`
  or `import FILE.csv` (columns email,event[,note][,event_at]). The next email check applies them.

## Rules worth knowing

- **Throw-away / temp mail**: the curated community list in `engine/lists/disposable_domains.txt` (12,700+ domains,
  CC0; update with `python engine/disposable_update.py --apply`) = invalid, also for a subdomain of a listed domain.
  The business's own website domain is never called disposable.
- **No-reply address**: do not contact (status suppressed), not invalid.
- **Role address** (info@, sales@, reception@): a flag, never a minus, never rejected.
- **Near-miss domain**: one letter away from the business website's domain or from a big provider (`bigpnd.com`) =
  spelling 0 points, a suggested fix, never invalid; near the website's domain also -25 business match. Not for
  versions of its own domain a business often owns (only a hyphen, a plural s or a digit at the end differs, or a name
  under 5 letters).
- **DNS**: NXDOMAIN (does not exist) = invalid. No MX but an A / AAAA address = 5 points instead of 10 (RFC 5321
  section 5.1). Null MX = invalid (RFC 7505). Parked / for-sale domain = risky.
- **Unreachable domain**: no DNS answer on 5 runs in a row over at least 14 days = `unreachable_domain`: status risky
  (never invalid), asked again only every 30 days. The streak is stored in `email_domains.dns_fail_runs` /
  `dns_fail_since` (and in the local cache `engine/state/email_dns_cache.json`).
- **Daily refresh**: once a day the email checker asks DNS again for domains older than 30 days (at most 1,500 a day)
  and for no-answer domains. Switch it off: put `EMAIL_DAILY_REFRESH=off` in `engine/.env` and restart the checker.

## Where things are stored

| table | what |
|---|---|
| `email_checks` | one row per business + email: status, score, reasons, match_score, business_match, smtp_result, sources, shared_with / shared_brands, checked_at, previous status |
| `email_best` | one row per business: its best email, status, score, business match, and how many of its emails are verified (`verified_count`; the old column `likely_good_count` holds the same number) |
| `email_domains` | one row per domain: DNS answer, MX hosts, no-answer streak |
| `email_evidence` | one row per business + email found by the crawler: best page URL, page type, how (mailto / text / JSON-LD), every way and page type, pages seen, footer / designer-credit flags, first and last seen |
| `email_verify_items` | typed / pasted / uploaded emails checked from Admin > Email verifier (with business match and mailbox answer) |
| `email_events` | one row per event of an address: sent, hard_bounce, soft_bounce, complaint, unsubscribed, do_not_contact. Add-only |

SQL: `engine/sql/email_check_1.sql` ... `email_check_9.sql` (9 = rules v6: the new statuses and match columns).
