# Email validation logic (rules v6)

Written from the code on 25 December 2026 for rules version 6 (`ALGO_VERSION = 6`). Nothing here is a plan: it
describes what the code does. Open points are in section 10. The short version is [email_check.md](email_check.md).

Files read:

| File | What it does |
|---|---|
| [engine/email_rules.py](../engine/email_rules.py) | all rules: cleaning, the offline steps, the score, the status, the business match, the step results, the word lists |
| [engine/email_validate.py](../engine/email_validate.py) | the run: reads the emails, asks DNS, runs the mailbox check (when on), scores, picks the best email, saves |
| [engine/dns_lookup.py](../engine/dns_lookup.py) | the DNS questions behind steps 4–5 |
| [engine/email_smtp.py](../engine/email_smtp.py) | our own mailbox check behind steps 6–8, the per-server circuit breaker and the IP self test |
| [engine/email_evidence.py](../engine/email_evidence.py) | where the crawler found an email on a page (mailto / text / JSON-LD, contact page, "site by" credit) |
| [engine/sql/email_check_1.sql](../engine/sql/email_check_1.sql) … [email_check_10.sql](../engine/sql/email_check_10.sql) | the tables, allowed values and views (9 = rules v6; 10 = IP status and circuit breaker) |

The website shows the same steps, points and words from [web/lib/emailSteps.ts](../web/lib/emailSteps.ts) and
[web/lib/emailCheck.ts](../web/lib/emailCheck.ts). A cross-check on 25 December 2026 (20,160 generated cases: step
results, main reason, score lines, business match lines, words and constants) found them identical to the engine.

Signs used for step results (the same as on the website):

| Sign | Result | Meaning |
|---|---|---|
| ✓ | pass | the step is fine |
| ! | warning | it costs points or makes the email risky, but is not a fail |
| ✕ | fail | steps 1–5 and 7: the email is **invalid**. Step 11: business match only (it never makes an email invalid) |
| ? | unknown | DNS or the mail server gave no clear answer |
| – | not reached | an earlier step failed (or the email is "do not contact"), so this one was not looked at |
| ○ | not tested | steps 6–8 (the mailbox check did not run), or steps 10–11 for an email typed without a company |
| … | waiting | the domain has not been asked yet |

---

## 0. What changed in rules v6

1. **Two numbers.** The **score** (0–100) now says only how sure we are that the mailbox exists: each test adds what
   it proves (section 4). How well the email fits the company is a separate **business match** (`match_score`
   0–100, `business_match` high / medium / low, section 5). Before v6 both were mixed in one score.
2. **New statuses**, decided by the tests and not by score bands: `verified` (the mail server accepted the mailbox)
   and `unverified` (DNS fine, mailbox not tested). `likely_good` and `deliverable_unverified` are gone; they and the
   v1 `valid` stay allowed for old results (`OLD_STATUSES`).
3. **No minus points in the score.** Role address, free mail and a random-looking address are flags with 0 points. A
   near-miss domain gets 0 for spelling instead of 5. Only the business match has minus points.
4. **Eleven steps** instead of ten: the template check joined the blocklists (step 3), and the mailbox check is three
   steps: the server answered (6), the mailbox was accepted (7), a made-up address was refused (8).
5. **Our own mailbox check only.** The mailbox check API was removed from the code (email_check_8.sql dropped its two
   empty tables). The SMTP check reads enhanced status codes: only a clear "no such mailbox" makes an email invalid;
   a policy block or a full mailbox is unknown. Port 25 counts as open only when the mail server's 220 greeting
   arrives (a VPN can accept the connection and pass nothing on).
6. **Typed emails are not capped any more** (the v5 "at most 69 when nobody published it" rule is gone): the score is
   about the mailbox, and a typed address can be verified like any other.
7. **email_check_9.sql** (run 25 Dec 2026): the new statuses; `match_score` / `business_match` on `email_checks`,
   `email_best` and `email_verify_items`; `email_best.verified_count`; `email_verify_items.smtp_result`; new columns
   at the end of the views `email_check_progress` and `email_check_provider_counts`.

Because `ALGO_VERSION` changed, the next run with `--apply` scores every saved email again (done 25 Dec 2026).

**26 Dec 2026: an honest mailbox check from a home IP** (still rules v6, `ALGO_VERSION` 6: no saved result changes;
a dry run gave 16,701 of 16,701 the same).
- The home IP is on the **Spamhaus PBL** (DNS answer 127.0.0.11, asked 26 Dec 2026): a list of home / dynamic IPs.
  Hostinger answers every `RCPT TO` from it with `550 5.7.1 ... blocked using Spamhaus`, for a real and a made-up
  address alike. Such an answer is about our IP, never about the mailbox.
- Two new mailbox answers: **blocked** (the server refused our checker: blocklist, reputation, sender / HELO) and
  **not_probed** (not asked from this IP). Both give status **unknown**, never invalid (step 6).
- From this machine only **Google** mail servers are asked (`EMAIL_SMTP_PROVIDERS`, default Google; `all` on a
  server with a clean IP). Every other domain stays unknown "not probed from this IP".
- A **circuit breaker** per mail server stops asking a server that blocks us, says "try later" or does not answer
  (step 6). Its state is saved in `email_smtp_hosts` and shown on the admin page.
- An **IP self test** (at the checker's start and every 6 hours) asks our own domain's mail server about our own
  address; "blocked" is shown on the admin page as "our IP is blocked".
- **email_check_10.sql** (run 26 Dec 2026): the table `email_smtp_hosts` and 4 columns on
  `email_checker_heartbeat` (`ip_status`, `ip_note`, `ip_checked_at`, `smtp_mode`).

---

## 1. The whole run, in order

**A. Collected emails** (`check_emails` in email_validate.py):

1. **Read.** Every business that is not merged into another one and has an email (`businesses.email` or
   `businesses.emails`). Each different address (trimmed, lower case) is one *pair* (business + email). The one in
   `businesses.email` is the *primary* email.
2. **Read the proof for each pair:**
   - `field_sources` rows for the fields `email` / `emails`, turned into *source labels* (section 3, "Match points
     that belong to no step");
   - `email_evidence` rows from the crawler (one row per business + email);
   - `people` rows (`is_person = true`, not a duplicate): first and last names found on the business's website;
   - the business's suburb and city;
   - the `email_events` of each address (hard bounce, unsubscribed, complaint, do not contact).
3. **Steps 1–3 and the facts for the business match**, with no internet (`analyse`), one pair at a time. The first
   hard fail stops the checks for that email.
4. **Sharing** for all pairs together (`apply_sharing`, step 11): who else has the same address.
5. **Steps 4–5: DNS** for every domain that has no hard fail and needs asking (section 4.4). Each domain is asked
   once per run.
6. **Steps 6–8: mailbox** (`smtp_phase`), only with `--level smtp` (chosen-companies jobs from the website; the
   automatic checks only with `EMAIL_SMTP_BULK=on`), `EMAIL_SMTP_CHECK=on`, and `EMAIL_CHECK_HELO` /
   `EMAIL_CHECK_FROM` set. Only domains whose DNS answer is `ok` (MX records), only emails without a hard fail, and
   (except with `--all`) only emails without a fresh mailbox answer: answers are kept 30 days, "unknown", "no
   connection" and "blocked" only 6 hours, "not probed" never. Domains whose mail server is not of a provider in
   `EMAIL_SMTP_PROVIDERS` get **not_probed** without a connection; so do servers the circuit breaker paused.
7. **Score and status** for every pair (`score`, section 4), then the **business match** (`match_for`, section 5).
8. **Best email per business** (section 6).
9. **Save.** Only new or changed rows are written, and nothing is written above 390 MB (section 7).

**B. Typed or uploaded emails** (Admin › Email verifier, `run_emails_job`). The same rules run, but:
- no sources, evidence, people, suburb or sharing are used;
- `business` = a company name or website was given. Without one there is no business match and steps 10–11 are
  "not tested";
- the mailbox check runs for them too when it is on;
- the result goes to `email_verify_items`, not `email_checks`.

---

## 2. Two numbers

| Number | Question | Range | Used for |
|---|---|---|---|
| **score** (`score`) | does the mailbox exist? | 0–100 | with the status: can we send to it? |
| **business match** (`match_score`, `business_match`) | is this the company's own address? | 0–100: high 70+, medium 50–69, low below 50; `''` = not compared | choosing a company's best email; the "Business match" filter |

The status comes from the tests (section 4.2), never from a score band. The business match never changes the score
or the status. Invalid and do-not-contact emails get no business match.

---

## 3. The eleven steps

Steps 1–5 and 7 are **must-pass**: a fail there makes the email **invalid** (score 0), and the later steps are "not
reached". Steps 6 and 8 only add points. Step 9 is a flag. Steps 10–11 make the business match.

The code does NOT run the steps in their display order. The real order is in section 4.1.

### Before step 1: cleaning (`clean`)

The address is: trimmed; `mailto:` removed; anything after `?` removed; `%xx` codes decoded; zero-width spaces
removed; leftover page code at the start (`u003c`, `x3c`, `&gt;`, `&lt;`) removed; quotes, brackets, commas and
similar removed from both ends; a trailing dot removed; lower case.
If this changed anything, the reason `fixed_format` is added (**0 points**, shown only).

### Step 1: Format (+5)

**Rule** (`form`, in this order):
1. Exactly one `@`, else `bad_format`.
2. *(here the code runs step 2, spelling, before the rest of step 1)*
3. The part before `@` is 1–64 characters: letters, digits and ``! # $ % & ' * + / = ? ^ _ ` { | } ~ -``. Dots are
   allowed only between characters. Else `bad_format`.
4. The domain must convert to IDNA (international names), else `bad_format`.
5. Domain at most 253 characters, at least 2 parts, each part 1–63 letters / digits / hyphens, no hyphen at the start
   or end of a part. Else `bad_format`.
6. The last part is a file ending → `file_name` (e.g. `logo@2x.png`).
7. The last part is a known ending followed by a page word → `glued_text` (e.g. `name@site.com.auImportant`). A fix is
   suggested; the email is not changed.
8. The last part must be 2–24 letters, or `xn--…`. Else `bad_format`.

**Lists:**
- `FILE_EXT` (26), email_rules.py: png, jpg, jpeg, gif, svg, webp, bmp, ico, tif, tiff …
- `GLUE_TLDS` (14), email_rules.py: com, net, org, edu, gov, info, biz, au, nz, uk …
- `GLUE_WORDS` (44), email_rules.py: important, contact, phone, call, email, mobile, address, follow, facebook,
  instagram …

  A glued ending needs at least 2 more letters, and those letters must start with one of these words.
  So real long endings like `.community` are not touched.

**Points:** +5 (`POINTS['format']`). A fail → invalid, score **0**.
**Result:** pass, or fail (`bad_format`, `file_name`, `glued_text`).

### Step 2: Spelling (+5)

**Rule:**
1. If the domain is exactly in `TYPO` → `typo_domain`.
2. Otherwise, if the domain ends with a `TLD_TYPO` ending and is longer than that ending plus one character →
   `typo_domain`.

The corrected address is saved as a **suggestion** (`email_checks.suggestion`). The email itself is never changed.

**Lists:**
- `TYPO` (42), email_rules.py: gmial.com→gmail.com, gmai.com→gmail.com, gmail.co→gmail.com, gmail.cm→gmail.com,
  gmal.com→gmail.com, gamil.com→gmail.com, gnail.com→gmail.com, gmaill.com→gmail.com, gmail.con→gmail.com,
  gmail.om→gmail.com …
- `TLD_TYPO` (13), email_rules.py: .con→.com, .cmo→.com, .comm→.com, .coom→.com, .vom→.com, .xom→.com, .c0m→.com,
  .com.a→.com.au, .comau→.com.au, .con.au→.com.au …

3. Otherwise, if the domain is **one edit away** from the company website's domain (or its main part),
   and they are not the same → `near_site_domain`. For a domain that is neither free mail nor the website's: one
   edit away from a big provider in `BIG_PROVIDERS` → `near_provider_domain`. Both put the fix in the suggestion.
   Rules 1–2 are checked first, so a typo already in `TYPO` (gnail.com) stays a hard fail.
   **Guard** (website rule only): not flagged when the two names differ only by a hyphen, a plural s or a digit at the
   end, or when a name is shorter than 5 letters (`owned_variant`, `NEAR_MIN_NAME`). The same name with another
   ending is already a domain match, so it never gets here.

- `BIG_PROVIDERS` (12), email_rules.py: gmail.com, outlook.com, outlook.com.au, hotmail.com, hotmail.com.au,
  yahoo.com, yahoo.com.au, icloud.com, bigpond.com, bigpond.net.au …

**Points:** +5 (`POINTS['spelling']`). Rules 1–2: a fail → invalid, score **0**. Rule 3: the spelling test
gives **0** instead of 5, and `near_site_domain` also costs the business match **25** (`NEAR_PENALTY`).
Never invalid.
**Result:** pass, warning (`near_site_domain` / `near_provider_domain`; step 10 also warns for `near_site_domain`),
or fail (`typo_domain`).

In the real data (24 Dec 2026) rule 3 found 19 emails without the guard, all `near_site_domain`; the guard leaves
**7** (the 12 others differed by a hyphen, a plural s, a digit at the end, or were short names such as ava / ama).
In 3 of the 7 the website is the misspelt one (section 10).

### Step 3: Blocklists (+5)

**Rule** (in this order, after steps 1–2):
1. `third_party_known` if any of these:
   - the whole address is in `THIRD_PARTY_EMAILS`;
   - the domain is in `THIRD_PARTY_DOMAINS`;
   - the domain's organisation part is in `THIRD_PARTY_DOMAINS`.
2. `disposable` if the domain or one of its parent domains (mail.obcma.com → obcma.com) is in `DISPOSABLE`, unless
   it is the business's own website domain (a real business that happens to be on the list).
3. `placeholder` if any of these (the domain's relation to the website, 10b, is worked out just before, because
   rule c needs it):
   - (a) the domain is in `PLACEHOLDER_DOMAINS`;
   - (b) the part before `@` is in `PLACEHOLDER_LOCAL_ALWAYS`;
   - (c) the part before `@` is in `PLACEHOLDER_LOCAL_WEAK`, and the email domain is **not** the company website;
   - (d) the part before `@` (letters and digits only) contains a word from `PLACEHOLDER_IN_LOCAL`.
4. `no_reply` if any of these. **Not a fail**: the email is "do not contact" (status suppressed, section 4.2):
   - the part before `@` is in `NO_REPLY`;
   - its first two pieces joined are in `NO_REPLY` (`no.reply@`);
   - it starts with `noreply` or `no-reply`.

**Lists:**
- `THIRD_PARTY_EMAILS` (4), email_rules.py: impallari@gmail.com, julieta.ulanovsky@gmail.com, aajohan@gmail.com,
  wweeiihhuuaanngg@gmail.com
- `THIRD_PARTY_DOMAINS` (25), email_rules.py: sentry.io, ingest.sentry.io, sentry.wixpress.com,
  sentry-next.wixpress.com, wixpress.com, latofonts.com, impallari.com, typemade.mx, rfuenzalida.com, sansoxygen.com …
- `DISPOSABLE`: 56 domains written in email_rules.py (mailinator.com, guerrillamail.com, 10minutemail.com …)
  plus the community list `engine/lists/disposable_domains.txt` (12,731 domains, CC0; updated with
  `python engine/disposable_update.py --apply`).
- `PLACEHOLDER_DOMAINS` (25), email_rules.py: example.com, example.org, example.net, example.edu, example.com.au,
  mysite.com, domain.com, yourdomain.com, your-domain.com, yourdomain.com.au …
- `PLACEHOLDER_LOCAL_ALWAYS` (27), email_rules.py: example, yourname, your.name, your_name, yourmail, youremail,
  your.email, your-email, your_email, your …
- `PLACEHOLDER_LOCAL_WEAK` (19), email_rules.py: name, email, user, test, testing, test123, abc, abc123, xyz, xxx …
- `PLACEHOLDER_IN_LOCAL` (4), email_rules.py: placeholder, yourname, youremail, loremipsum
- `NO_REPLY` (13), email_rules.py: noreply, no-reply, no_reply, donotreply, do-not-reply, do_not_reply, dontreply,
  mailer-daemon, mailerdaemon, postmaster …

**Points:** +5 (`POINTS['blocklist']`). A fail → invalid, score **0**.
**Result:** pass, or fail (`third_party_known`, `disposable`, `placeholder`). A no-reply address shows every step as
"not reached".

### Step 4: Domain works (+5)

**How DNS is asked** (`mail_info` in dns_lookup.py):
1. Ask for MX records.
   - "The name does not exist" (NXDOMAIN) → `nxdomain`.
   - MX records that are all `.` or empty → `null_mx` (RFC 7505: "this domain takes no mail").
   - Other MX records → `ok`.
2. No MX: ask for an A address, then an AAAA address.
   - NXDOMAIN → `nxdomain`.
   - An address → `no_mx`.
   - Nothing → `no_mail`.
3. No answer from any DNS server:
   - saved as `servfail` if a server said "server failure";
   - saved as `error` for a timeout or anything else (for example "refused").

   Each question is tried with a 3-second wait, then an 8-second wait, on every DNS server of the PC. At most 25
   questions per second for the whole program.
4. In email_validate.py, `ok` becomes `parked` when the first MX host ends with a `PARKED_MX` name.

**Lists:**
- `PARKED_MX` (4), email_rules.py: sedoparking.com, parkingcrew.net, above.com, bodis.com
- DNS servers: `EMAIL_DNS_SERVERS` in engine/.env, else the Windows ones.

**No answer is never a "no"** (email_validate.py):
- An `error` / `servfail` domain is asked again after **12 hours** (`NO_ANSWER_RETRY_HOURS`), on the next run after that.
- Every run in which the domain is asked and gives no answer adds 1 to a streak (`dns_fail_runs`, start time
  `dns_fail_since`). The streak goes back to 0 when the domain answers.
- When the streak reaches **5 runs** and spans at least **14 days**, the rules see the domain as `unreachable`. It is
  then asked only every **30 days**.

**Result and points** (steps 4 and 5 add their points together, only for `ok` and `no_mx`):

| DNS answer | Reason | Step 4 | Effect |
|---|---|---|---|
| ok, no_mx | – | ✓ pass | **+5**, and step 5 |
| nxdomain | `domain_not_found` | ✕ fail | **invalid, score 0** |
| parked | `parked_domain` | ! warning | **risky**, no more points (score 15) |
| unreachable (streak above) | `unreachable_domain` | ! warning | **risky**, never invalid (score 15) |
| error / servfail | `dns_failed` | ? unknown | status **unknown** (score 15) |
| not asked yet | `dns_not_checked` | … waiting | status **unknown** (score 15) |

The scores in brackets are steps 1–3 (5 + 5 + 5; 10 with a near-miss domain).

### Step 5: Mail server (+10)

**Rule:** the same DNS answer as step 4.

| DNS answer | Reason | Step 5 | Points | Effect |
|---|---|---|---|---|
| ok (MX records) | `mx_ok` | ✓ pass | **+10** | – |
| no_mx (only an A / AAAA address; RFC 5321 §5.1 "implicit MX": mail may still arrive) | `no_mx` | ! warning | **+5** (`NO_MX_POINTS`) | the mailbox check does not ask such domains (section 1, A6) |
| null_mx | `null_mx` | ✕ fail | – | **invalid, score 0** |
| no_mail | `no_mail_server` | ✕ fail | – | **invalid, score 0** |
| parked | `parked_domain` | ! warning | 0 | risky (step 4) |
| error / servfail / unreachable | (step 4 reason) | ? unknown | 0 | – |
| not asked yet | `dns_not_checked` | … waiting | 0 | – |

`MX_PROVIDERS` (34) in email_rules.py names the mail provider for display only (no points). First 10: google.com→Google,
googlemail.com→Google, outlook.com→Microsoft, hotmail.com→Microsoft, zoho.com→Zoho, zoho.com.au→Zoho, zoho.eu→Zoho,
yahoodns.net→Yahoo, icloud.com→Apple iCloud, secureserver.net→GoDaddy …

### Step 6: Server answered (+10)

**The mailbox check** (email_smtp.py, `probe_domain`; it runs only as section 1, A6 says): connect to the domain's
first MX host (the second one if the first fails), wait for its `220` greeting, say `EHLO` with our host name
(`EMAIL_CHECK_HELO`), `MAIL FROM` with our address (`EMAIL_CHECK_FROM`), then `RCPT TO` for at most 5 addresses of
the domain, then one made-up address (step 8), then `RSET` and `QUIT`. **No message is sent** (no `DATA`). One
connection per mail server at a time, at least 3 seconds between connections to the same server, 4 domains at once.
If the server refuses our `MAIL FROM` (blocklist / sender text) every address of that batch is "blocked"; a 4xx there
is "unknown". After the first `RCPT TO` answer that blocks us or says "try later", nothing more is asked on that
connection: the other addresses get the same answer.

**Which servers are asked** (`smtp_providers`, `probe_allowed` in email_validate.py): only domains whose first MX
host belongs to a provider in `EMAIL_SMTP_PROVIDERS` (names from `MX_PROVIDERS`; default `Google`; `all` = every
server). From the home PC Google answered the mailbox question itself (25 Dec 2026: gmail.com 250 for a real and 550
5.1.1 for a wrong address), while Hostinger refused the IP. Every other domain: **not_probed**, no connection.

**Circuit breaker** (`Breaker` in email_smtp.py), per mail server host:

| What happened | Host becomes | Not asked for |
|---|---|---|
| a block answer (greeting, `MAIL FROM` or `RCPT TO`: blocklist, reputation, our IP, sender / HELO refused) | blocked (`ip_blocked`) | 24 hours (`BLOCK_HOURS`) |
| a 4xx (greylisting, busy, rate limit) | paused (`temp_refused`) | 30 minutes (`TEMP_MINUTES`) |
| no greeting / timeout / reset, 2 times in a row (`FAILS_TO_OPEN`) | paused (`no_connect`) | 30 minutes, doubled on every new pause, at most 6 hours |
| a clear answer (250, 550 5.1.1 …) | ok | – |

While a host is blocked or paused its addresses get **not_probed**. The state is kept per checker machine in
`email_smtp_hosts` (loaded when the email checker starts, saved after every batch and with every heartbeat).

**IP self test** (`self_test`, `ip_self_test`): at the email checker's start, every 6 hours (`IP_TEST_HOURS`) and in
`--check`: one connection to the mail server of our own sender domain, `RCPT TO` our own sender address (nobody
else's). 250 → `ok`; a block answer → `blocked` (its words kept, e.g. "blocked using Spamhaus"); no greeting →
`no_connect`. Saved on `email_checker_heartbeat` (`ip_status`, `ip_note`, `ip_checked_at`, `smtp_mode`).
`EMAIL_IP_SELF_TEST=off` switches it off.

| Mailbox answer (`smtp_result`) | Step 6 | Points |
|---|---|---|
| accepted, catch_all, unknown | ✓ pass | **+10** (`POINTS['smtp']`) |
| rejected | ✓ pass | – (invalid, step 7) |
| no_connect (no mail server greeted us: down, or port 25 blocked / unstable) | ? unknown (`smtp_no_connect`) | 0 |
| blocked (the server refused our checker) | ? unknown (`smtp_ip_blocked`) | 0 |
| not_probed (not asked from this IP: provider not asked, or the server is paused) | ? unknown (`smtp_not_probed`) | 0 |
| '' (not tested) | ○ not tested | 0 |

### Step 7: Mailbox (+50)

**How one `RCPT TO` answer is read** (`_verdict`):
- `250` / `251` → **accepted**;
- a 4xx / 5xx whose text refuses OUR checker (`is_block`: Spamhaus, SpamCop, Barracuda, SORBS, "blocked using",
  "listed", "client host", "your IP", "IP address", reputation, reverse DNS / PTR, dynamic / residential IP, "not
  authorised to send", sender or HELO refused) → **blocked**;
- not a 5xx (`252` "cannot check", any other 4xx: greylisting, busy, rate limit) → **unknown**;
- a 5xx that is a full mailbox (`5.2.2`, "over quota"), a policy code (`5.7.x`) or about the sender → **unknown**;
- a 5xx with an enhanced code that answers for the mailbox (`NO_MAILBOX`: 5.1.1, 5.1.3, 5.1.6, 5.1.10, 5.2.1, 5.4.1)
  → **rejected** (a blocklist or our IP in the text was already "blocked" above);
- a 5xx without such a code whose text says "user unknown" (and nothing about blocks, policy, sender, SPF …) →
  **rejected**;
- anything else → **unknown**. When in doubt the answer is unknown: a wrong "invalid" costs a real customer.

An address **accepted** by a domain that also accepted the made-up address becomes **catch_all**.

| Mailbox answer | Reason | Step 7 | Points | Status |
|---|---|---|---|---|
| accepted | `mailbox_ok` | ✓ pass | **+50** (`POINTS['mailbox']`) | **verified** |
| catch_all (accepted by a server that says yes to every address) | `accept_all` | ! warning | **+10** (`ACCEPT_ALL_POINTS`) | **risky** |
| unknown | `smtp_unknown` | ? unknown | 0 | **unknown**, asked again after 6 hours |
| no_connect | `smtp_no_connect` | ? unknown | 0 | **unknown**, asked again after 6 hours |
| blocked | `smtp_ip_blocked` | ? unknown | 0 | **unknown**, never invalid; the server is not asked for 24 hours |
| not_probed | `smtp_not_probed` | ? unknown | 0 | **unknown**, never invalid; decided again on every check |
| rejected | `mailbox_not_found` | ✕ fail | – | **invalid, score 0** |
| an email to it bounced hard (`email_events`) | `hard_bounce` | ✕ fail | – | **invalid, score 0**, and do not contact |
| '' (not tested) | `mailbox_not_checked` | ○ not tested | 0 | **unverified** |

**Email events** (`email_events`): matched by address on every business. `hard_bounce` fails step 7 (above).
`unsubscribed`, `complaint` or `do_not_contact` → status **suppressed**, score 0, every step "not reached": nothing
else counts, and it wins over a hard bounce. `sent` and `soft_bounce` change nothing.

### Step 8: Not accept-all (+10)

**Rule:** in the same connection as step 7, `RCPT TO` a made-up address on the same domain (14 random letters and
digits + `-no-such-mailbox`). What the domain said is kept per domain (normal | catch_all | unknown) and used for its
other addresses.

| Made-up address | Mailbox answer | Reason | Step 8 | Points |
|---|---|---|---|---|
| refused | accepted | – | ✓ pass | **+10** (`POINTS['catch_all']`) |
| no clear answer (or not asked) | accepted | `catch_all_unclear` | ? unknown | 0 (verified with 90) |
| accepted too | catch_all | `accept_all` + a level | ! warning | the level (risky, step 7) |
| – | anything else | – | ○ not tested | 0 |

**Accept-all levels (28 Dec 2026, `catch_all_level`):** the server says yes to every address, so no SMTP test can
tell a real mailbox from a made-up one; only a bounce can. Other signs decide a level (still **risky**, never verified):

| Level | When (first that fits) | Points on top of `ACCEPT_ALL_POINTS` |
|---|---|---|
| `catch_all_likely_bad` | near-miss domain (one letter off its website / a big provider) | −10 |
| `catch_all_likely_good` | on its own website / contact page / JSON-LD, seen by 2+ sources, or a person's name from that site | +15 |
| `catch_all_likely_bad` | random-looking (xk7qz9@) and not published | −10 |
| `catch_all_likely_good` | role address (info@, sales@) | +15 |
| `catch_all_unsure` | nothing either way | 0 |

`CATCH_ALL_LEVELS` in email_rules.py and emailSteps.ts. No database row was accept-all on 28 Dec, so nothing was
re-scored and `ALGO_VERSION` stays 6.

### Step 9: Looks real (flag)

**Rule** (`looks_random`, on the part before `@` without `. _ + -`): random if any of these:
1. 16+ characters, all hex (0-9, a-f);
2. 8+ digits and at most 2 letters;
3. 7+ consonants in a row;
4. 2+ digits, 5+ letters with no vowel at all (a e i o u y), and at least 2 "letter → digits → letter" switches
   (`xq7zkw9p`).

It counts only when the email does **not** carry the company name (name level 0) and does **not** carry a person's
name (step 10).

| Result | Reason | Points |
|---|---|---|
| ! warning | `random_looking` | **0**: a flag, shown, nothing lost |
| ✓ pass | – | 0 |

### Step 10: Fits the company (business match; company emails only, "not tested" on its own)

**10a. The company's own website** (`own_site`):
- The host of `website_url` (else the `domain` column), `www.` removed.
- Wrapped links are opened (`REDIRECTORS`: Outlook Safe Links `url=`, google.com `q=`, l.facebook.com / lm.facebook.com
  `u=`).
- It is **empty** when the host is a whole government site (a suffix such as nsw.gov.au), or when its organisation part
  is in `PLATFORM_SITES`. A Wix, Square or Facebook page is not the company's own website.

- `PLATFORM_SITES` (101), email_rules.py: wixsite.com, wix.com, wixstudio.com, square.site, squareup.com, square.com,
  placeweb.site, weebly.com, wordpress.com, blogspot.com …
- `SUFFIXES` (61), email_rules.py: endings with more than one part, used to find the organisation part
  (mail.abc.com.au → abc.com.au). First 10: com.au, net.au, org.au, edu.au, gov.au, asn.au, id.au, csiro.au, info.au,
  act.gov.au …

**10b. How the email domain relates to the website** (`rel`):

| rel | When |
|---|---|
| `no_website` | no own website, and not free mail |
| `free` | the email domain is in `FREE` (with or without a website) |
| `match` | the same domain; or one is a subdomain of the other; or the same organisation part; or the same name part with another ending (website name part 4+ letters, not a generic word, neither a public-body domain: `zambrero.com` for `zambrero.com.au`) |
| `other` | anything else |

- `FREE` (101), email_rules.py: gmail.com, googlemail.com, hotmail.com, hotmail.com.au, hotmail.co.nz, hotmail.co.uk,
  outlook.com, outlook.com.au, outlook.co.nz, live.com …

**10c. Does the email carry the company name?** Name level 2 = clearly, 1 = partly, 0 = no.
- `match`: not looked at (the domain already says it).
- `other` / `no_website`: the highest of:
  1. `name_match`(company name, email domain name part);
  2. level 2 if the part before `@` and the domain name part together carry 2+ distinctive name words;
  3. level 2 if a 5+ letter piece of the part before `@` is a short form of the name.
- `free`: `name_match`(company name, part before `@`). A level 2 on a part shorter than 6 characters becomes 1
  (`john@gmail.com` is not "John's Plumbing").
- `name_match` gives **2** when any of these is true:
  - the label is the initials (3+), or starts with them and is at most 4 letters longer, or is a short form of the
    name;
  - every name word of 3+ letters is in it, and it has 8+ characters;
  - 2+ name words are in it, it has 8+ characters, and those words cover 75%+ of it;
  - it IS one distinctive word, or holds 2+ distinctive words;
  - it holds a distinctive word, at least 60% of the 3+ letter name words, and has 5+ characters.

  It gives **1** when it holds a distinctive word of 5+ letters.
  - A long word (7+ letters) also counts when only its first 5+ letters appear (`physio` for `physiotherapy`).
  - "Distinctive" = not in `GENERIC`, and 4+ letters (3 letters only if the label starts with it or is it).
  - Words in `STOP` are dropped first.
- **Website name in the email** (`site_match`): for `other` / `free`, when the website name part has 4+ letters, is not
  generic, and the level is still below 2. It matches if:
  - the website name is a piece of the part before `@` (for free mail only when it has 5+ letters); or
  - (6+ letters) it appears anywhere in the part before `@`; or
  - (`other` only) the email domain name and the website name start the same way (both 5+ letters).

  The result is level 2 for `other`. For free mail it is 2 only if the website name itself matches the company name,
  else 1.
- `GENERIC` (172), email_rules.py: psychology, psychologist, psychologists, counselling, counseling, counsellor, health,
  medical, centre, center …
- `STOP` (13), email_rules.py: the, and, of, for, a, an, pty, ltd, limited, inc, co, company, &

**10d. A person's name** (`named_match`):
- the first or last name of a person found on the business's site (`people` table);
- the name has 3+ letters and is not in `ROLE`, `GENERIC` or `STOP`;
- it is a piece of the part before `@`, or that part starts with it, or (5+ letters) it is anywhere in it.

**10e. Points** (business match, start **55** = `MATCH_START`; exactly one line of the first table, then 10d on
top):

| Case (checked in this order) | Reason(s) | Points |
|---|---|---|
| rel = match | `domain_match` | **+30** |
| rel = free, level 2 | `free_name_match`, `free_email` | **+22** |
| rel = free, level 1 | `free_name_partial`, `free_email` | **+10** |
| rel = free, level 0 | `free_email` | **0** (free mail alone is never a minus) |
| level 2 (other / no_website) | `site_name_match` (website name) or `name_match` | **+22** |
| level 1 (other / no_website) | `name_partial` | **+10** |
| rel = no_website, level 0 | `no_website` | **0** |
| anything else (rel = other, level 0) | `other_domain` | **−10** |
| **plus**: a person's name from 10d | `named_match` | **+15** (always) |

**10f. Free mail not on its own website.** A company's free-mail address gets a business match of **at most 69**
(medium, reason `free_not_on_site`) unless it was found on the company's **own** website. That means:
- the source label `website` (the crawler) or `website_old` (the old Google scraper's site crawl); or
- an `email_evidence` row whose page is on the company's own website. Facebook, Wix or link pages don't count, and a
  company with no own website never passes this test.

The cap comes last, after the match is kept between 0 and 100, and the reason is added only when the cap lowers the
number. A mailbox answer does not lift it (since v6 the mailbox only counts in the score).

**10g. Near-miss domain.** `near_site_domain` (step 2) costs the business match **25** (`NEAR_PENALTY`).

**Result:**

| Step 10 | When |
|---|---|
| ○ not tested | email on its own |
| ! warning | `free_not_on_site` or `near_site_domain` is there (even with a name match) |
| ✓ pass | `domain_match`, `name_match`, `site_name_match`, `free_name_match` or `named_match` is there |
| ! warning | else `name_partial`, `free_name_partial`, `other_domain`, `no_website` or `free_email` is there |
| ✓ pass | else |

### Step 11: Not shared (business match; company emails only, "not tested" on its own)

**Rule** (`apply_sharing`, over **all** collected pairs at once; typed emails are never compared):
1. Group the pairs by cleaned address (hard fails left out).
2. `businesses` = how many businesses have it.
3. `organisations` = those businesses joined into groups when they have the same website organisation part or the same
   *brand key* (the first distinctive word of the name). Then `organisations` = the larger of that number and the
   number of different websites the address was seen on (`email_evidence`).
4. Fewer than 2 businesses and fewer than 3 organisations → not shared.
5. Else, the first rule that fits:

| Rule (in this order) | Share rule | Reason | Match points | Step 11 |
|---|---|---|---|---|
| rel = match | chain | `chain` | 0 | ✓ pass |
| name level 2 | shared_owner (its own name is in the email) | `shared_owner` | 0 | ✓ pass |
| 3+ organisations | third_party | `third_party_shared` | **−50** | ✕ fail |
| exactly 2 organisations | shared_unrelated | `shared_unrelated` | **−10** (**0** when rel = other: the domain is already not the company's) | ! warning |
| 3+ businesses and rel = other | shared_other_domain | `shared_other_domain` | **−15** | ! warning |
| else | chain | `chain` | 0 | ✓ pass |

6. **"Site by / designed by" credit**: the crawler marked the address as a web designer's credit, rel is not `match`,
   and the name level is below 2 → reason `footer_credit`, and the sharing points become **at most −40** in total.
   Example: shared_unrelated −10 → −40; third_party −50 stays −50. Step 11 = ✕ fail.

How the crawler decides "credit" (`credit_for`, email_evidence.py). Either:
- the address comes within 80 characters after a credit phrase, with no other address in between; or
- the name after the phrase (its first 4 words) is part of the address: the joined name if 5+ characters, or any word
  of 4+ letters that is not in `CREDIT_STOP`.

- Credit phrase (`CREDIT_RE`, email_evidence.py) = one of these words, then optionally "and <word>", then "by":
  site, website, web site, web design, designed, design, developed, development, built, created …
  (also made, powered, hosted, maintained, managed, seo, marketing).
- `CREDIT_STOP` (22), email_evidence.py: agency, and, creative, design, designs, digital, group, ltd, marketing,
  media …

### Match points that belong to no step

These count in the business match only (company emails). The website lists them under the match, without a step
number.

**Branch:** `branch_match` **+3** when the business's suburb or city (4+ letters) is inside the letters of the part
before `@`.

**Evidence:**
1. Source labels come from `field_sources` (`source_label`):

   | `field_sources` row | Label |
   |---|---|
   | `overture` with note `real_source=X` | X (meta, foursquare, alltheplaces, uberall, birdeye, renderseo) |
   | `overture` without such a note | `overture` |
   | `google` | `website_old` |
   | `website_crawl` | `website` |
   | note contains `merge #` | skipped |
   | anything else | the source name |

2. Points per label (`QUALITY`, email_rules.py). Each reason counts once (two listings = +8 once):

   | Labels | Reason | Points |
   |---|---|---|
   | uberall, birdeye, alltheplaces | `official_listing` | +8 |
   | website | `found_on_website` | +5 |
   | website_old, unless the email's domain is another organisation's | `found_on_website` | +5 |
   | meta | `facebook_page` | +3 |
   | foursquare, renderseo, overture | – | 0 |

3. From `email_evidence` (filled by the crawler):
   - on a contact or about page: `contact_page` **+5**;
   - in the site's structured data (JSON-LD): `structured_data` **+3**.

   A page counts as "contact" or "about" from words in its address:
   - `CONTACT_WORDS`: contact, get-in-touch, getintouch, enquir, reach-us, find-us, location;
   - `ABOUT_WORDS`: about, team, our-story, who-we-are, staff, people, meet-.

   Text that only appears inside a footer (a `<footer>` tag, or class / id / role matching footer, colophon,
   contentinfo, site-info, copyright) has page type `footer`, which is neither.
4. Points 2 and 3 together: **at most 12**.
5. Agreement between sources. Each label belongs to a family: `website` → website, `website_old` → google, every other
   label → overture.
   - 3 families: `all_sources_agree` **+15**;
   - 2 families: `sources_agree` **+10**.
6. All evidence together: **at most 20**.

**Kind** (shown, **0 points**):
- `role` if the part before `@` (or its first piece) is in `ROLE`;
- `personal` if a person matched, or it is exactly two letter-only pieces (the second 2+ letters, neither in ROLE /
  GENERIC);
- else `generic`.

Only `role` adds a reason (`role`: a flag in the score's reasons, 0 points).

- `ROLE` (119), email_rules.py: info, information, admin, administration, administrator, office, contact, contactus,
  enquiries, enquiry …

---

## 4. From steps to the status and the score

### 4.1 The order the rules run in

`analyse` (offline, one email of one business):
1. clean the address (`clean`);
2. format and spelling (`form`): `bad_format`, `typo_domain`, `glued_text`, `file_name`. A typo or glued text keeps the
   address as it was found and saves the fix as a suggestion;
3. `third_party_known`, then `disposable` (step 3);
4. the domain's relation to the website (`rel`, 10b), then `placeholder`, then `no_reply` (step 3);
5. a near-miss domain (step 2, rule 3);
6. name level, website name, person, branch (10c, 10d, branch);
7. looks random (step 9), kind.

Then `apply_sharing` over all pairs (step 11), DNS (steps 4–5), the mailbox check (steps 6–8), `score` and `match_for`.

### 4.2 `score`: the exact order

1. `email_events` has unsubscribed / complaint / do_not_contact → **suppressed**, score 0, only those reasons.
2. A no-reply address → **suppressed**, score 0 (`no_reply`).
3. A hard fail → **invalid**, score 0, the first of: the hard fail from `analyse`; `hard_bounce` (email_events); the DNS
   answer nxdomain → `domain_not_found`, null_mx → `null_mx`, no_mail → `no_mail_server`; the mailbox answer rejected
   → `mailbox_not_found`.
4. The business match's reasons (company emails; its number comes from `match`). Format +5, blocklist +5. Spelling +5,
   or for a near-miss domain 0 and the reason `near_site_domain` / `near_provider_domain`. The flags `free_email`,
   `role`, `random_looking` (0 points).
5. DNS not asked yet → **unknown** (`dns_not_checked`). Parked → **risky** (`parked_domain`); unreachable → **risky**
   (`unreachable_domain`); error / servfail → **unknown** (`dns_failed`). No more points.
6. DNS ok → domain +5, MX +10 (`mx_ok`); no_mx → domain +5, +5 (`no_mx`).
7. The mailbox answer:
   - accepted → server answered +10, mailbox +50 (`mailbox_ok`), +10 more when the domain refused the made-up address
     (else `catch_all_unclear`) → **verified**;
   - catch_all → +10, +10 (`accept_all`), plus its level +15 / 0 / −10 → **risky**;
   - unknown → +10 (`smtp_unknown`) → **unknown**; no_connect → +0 (`smtp_no_connect`) → **unknown**;
     blocked → +0 (`smtp_ip_blocked`) → **unknown**; not_probed → +0 (`smtp_not_probed`) → **unknown**;
   - not tested → `mailbox_not_checked` → **unverified**.
8. `fixed_format` (the cleaning changed something) is added last, 0 points.

### 4.3 The statuses

| Status | When | Score |
|---|---|---|
| **verified** | the mail server accepted the mailbox | 80–100: 100 every test passed; 90 made-up address unclear; 95 near-miss domain or no MX |
| **unverified** | DNS ok (or only an A address), the mailbox not tested | 20–30: 30; 25 near-miss domain or no MX; 20 both |
| **risky** | accept-all server (30–65: likely good 60–65, unsure 45–50, likely bad 30–40), parked or unreachable domain (10–15) | 10–65 |
| **unknown** | DNS not asked yet or no answer (10–15); the mail server gave no clear answer (35–40), none was reached, it refused our checker's IP, or it was not asked from this IP (20–30) | 10–40 |
| **invalid** | a hard fail (steps 1–5, 7, a hard bounce) | 0 |
| **suppressed** | do not contact: no-reply address, unsubscribed, complaint, do-not-contact list | 0 |

`email_checks.do_not_contact` is true for suppressed and for a hard bounce; such addresses are never exported.
An unknown email's score is **provisional**: it changes when the missing answer comes.

### 4.4 Every number

| Number | Value | Where |
|---|---|---|
| points per test | format 5, spelling 5, blocklist 5, domain 5, mail server 10, server answered 10, mailbox 50, not accept-all 10 | `POINTS` |
| no MX, only an A / AAAA address | 5 | `NO_MX_POINTS` |
| accepted by an accept-all server | 10, then its level +15 / 0 / −10 | `ACCEPT_ALL_POINTS`, `CATCH_ALL_LEVELS` |
| business match start / high / medium | 55 / 70+ / 50–69 | `MATCH_START`, `MATCH_HIGH`, `MATCH_MEDIUM` |
| free mail not on its own website | at most 69 | `FREE_OFF_SITE_MAX` |
| near-miss own domain | −25 business match | `NEAR_PENALTY` |
| near-miss guard: shortest name compared | 5 letters | `NEAR_MIN_NAME` |
| a DNS or mailbox answer is used for | 30 days | `FRESH_DAYS` (email_validate.py) |
| mailbox answer unknown / no_connect / blocked asked again after | 6 hours | `SMTP_RETRY_HOURS` |
| mail servers asked from this machine | Google (`all` on a clean server) | `EMAIL_SMTP_PROVIDERS`, `DEFAULT_PROVIDERS` |
| circuit breaker: blocked / try later / no answer | 24 hours / 30 minutes / 30 minutes after 2 in a row, doubled, at most 6 hours | `Breaker` in email_smtp.py |
| IP self test | at start and every 6 hours | `IP_TEST_HOURS` |
| a no-answer domain asked again after | 12 hours | `NO_ANSWER_RETRY_HOURS` |
| unreachable domain | no answer on 5 runs over 14+ days, then asked every 30 days | `UNREACHABLE_RUNS`, `UNREACHABLE_DAYS` |
| old domains looked up again per `--auto` run | at most 1,500 | `AUTO_REFRESH_MAX` |
| nothing is written above | 390 MB | `SIZE_GUARD_MB` |
| mailbox check: addresses per connection, pause per server, MX hosts tried | 5, 3 s, 2 | `MAX_PER_SESSION`, `PAUSE` (email_smtp.py) |
| DNS / mailbox questions at once | 8 / 4 | `DNS_THREADS`, `SMTP_THREADS` |

---

## 5. The business match: the exact order (`match`)

Only for a company's email (`business = True`). `match_for` gives `(0, '')` for an invalid or suppressed email.

1. Start 55.
2. Who it belongs to (10e), plus a person's name +15 (10d).
3. Branch +3.
4. Evidence: source labels and the crawler's page facts, together at most 12; sources agree +10 / +15; all evidence at
   most 20.
5. Sharing (step 11): the worst of third_party −50, shared_unrelated −10 (0 for another domain), shared_other_domain
   −15, and a "site by" credit (at most −40). It counts once.
6. Near-miss own domain −25 (10g).
7. Kept between 0 and 100.
8. Free mail not found on its own website: at most 69 (10f).

Label: **high** 70+, **medium** 50–69, **low** below 50.

---

## 6. Which email is shown for a company

Each business gets one best email (`best`, saved in `email_best`). Order:
1. the status, ranked verified > unverified (and the old likely_good / deliverable_unverified / valid) > unknown >
   risky > invalid > suppressed;
2. then the higher business match;
3. then the higher score;
4. then the primary email.

`email_best.verified_count` counts the business's verified emails; the old column `likely_good_count` (called
`valid_emails` before email_check_6.sql) gets the same number. A business with no email left gets status `none`.

---

## 7. What is saved where (SQL)

| Table / view | One row per | Notes |
|---|---|---|
| `email_checks` (email_check_1.sql) | business + email (`unique (business_id, raw_key)`) | status, score, reasons, kind, free, `domain_rel`, sharing counts, sources, suggestion, DNS status, provider, mailbox answer (`smtp_result`, `smtp_checked_at`), level, `algo_version`, previous status / score; `reason` and `do_not_contact` (email_check_7.sql); `match_score` and `business_match` (email_check_9.sql). Allowed statuses: verified, unverified, risky, unknown, invalid, suppressed, and the old likely_good, deliverable_unverified, valid |
| `email_best` | business | best email (section 6): status (as above plus `none`), score, reason, do_not_contact, `business_match`, `match_score`, `verified_count` |
| `email_domains` | domain | DNS status (`''`, ok, no_mx, null_mx, nxdomain, no_mail, parked, servfail, error), MX hosts, what the mailbox check found out about the domain, and (email_check_4.sql) `dns_fail_runs` / `dns_fail_since` for the unreachable streak |
| `email_evidence` (email_check_3_2.sql) | business + email | best page URL, method (mailto / text / jsonld), page type (contact / about / footer / other), every method and page type, number of pages, only-in-footer, credit, 120 characters of context, first / last seen |
| `email_verify_jobs`, `email_verify_items` (email_check_2.sql) | job / typed email | typed and uploaded checks; item statuses: pending + the statuses above; `match_score`, `business_match`, `smtp_result` (email_check_9.sql) |
| `email_check_runs` | run | progress and counts (statuses, business match, step tally), shown live on the website |
| `email_checker_heartbeat` (email_check_2.sql, email_check_10.sql) | checker machine | last beat, state, message; `ip_status` (ok / blocked / unknown / no_connect / off), `ip_note` (the server's words), `ip_checked_at`, `smtp_mode` |
| `email_smtp_hosts` (email_check_10.sql) | checker machine + mail server host | circuit breaker: state (ok / paused / blocked), reason (no_connect / temp_refused / ip_blocked), failures, pauses, last code and words, paused until; about OUR IP, never about a mailbox; admins read |
| `email_events` (email_check_5.sql, email_check_7.sql) | event | address, event (sent / hard_bounce / soft_bounce / complaint / unsubscribed / do_not_contact), when, note; add-only (a trigger refuses changes); admins read |
| `email_check_progress` (view) | – | totals per status and per business; business match counts (`match_high` … `businesses_match_low`, invalid and do-not-contact left out); the old columns stay in front |
| `email_check_provider_counts`, `email_check_reason_counts` (views) | provider / reason | for the admin page (`verified`, `unverified` per provider since email_check_9.sql) |

A local copy of the DNS answers (and what each domain said to the mailbox check) is kept in
`engine/state/email_dns_cache.json`. The newer answer wins when it and the database differ.

---

## 8. Examples

Made-up addresses, scored by the real functions (`analyse` → `apply_sharing` → `score` → `match_for`). The DNS and
mailbox answers are given by hand: nothing was looked up, read from or saved to the database. Company: "Smith
Plumbing", website smithplumbing.com.au, suburb Newtown.

| # | Case | Email | Status, score | Business match | Reasons |
|---|---|---|---|---|---|
| 1 | own domain, on its contact page, mailbox not tested | info@smithplumbing.com.au | unverified 30 | high 95 | domain_match, found_on_website, contact_page, role, mx_ok, mailbox_not_checked |
| 2 | the same, the mail server accepted it and refused the made-up address | info@smithplumbing.com.au | verified 100 | high 95 | … mx_ok, mailbox_ok |
| 3 | the same, the server says yes to every address | info@smithplumbing.com.au | risky 65 | high 95 | … mx_ok, accept_all, catch_all_likely_good |
| 4 | the same, the mail server gave no clear answer | info@smithplumbing.com.au | unknown 40 | high 95 | … mx_ok, smtp_unknown |
| 5 | free mail with the company name, only on Facebook | smithplumbing@gmail.com | unverified 30 | medium 69 | free_name_match, free_email, facebook_page, free_not_on_site, mx_ok, mailbox_not_checked |
| 6 | free mail of a person named on the company's site | john.smith@gmail.com | unverified 30 | high 97 | free_name_match, free_email, named_match, found_on_website, mx_ok, mailbox_not_checked |
| 7 | the domain only has an A address (no MX) | info@smithplumbing.com.au | unverified 25 | high 90 | domain_match, found_on_website, role, no_mx, mailbox_not_checked |
| 8 | one letter away from the website's domain, on Facebook | info@smithplumbng.com.au | unverified 25 | medium 55 | name_match, facebook_page, near_site_domain, role, mx_ok, mailbox_not_checked |
| 9 | a random-looking address on its own domain | xk7qz9wp@smithplumbing.com.au | unverified 30 | high 90 | domain_match, found_on_website, random_looking, mx_ok, mailbox_not_checked |
| 10 | a web designer's address on 3 unrelated businesses, after "site by" | hello@inkwellweb.com.au | unverified 30 | low 0 | other_domain, found_on_website, third_party_shared, footer_credit, role, mx_ok, mailbox_not_checked |
| 11 | a typo in a big provider's domain | jane@gmial.com | invalid 0 | – | typo_domain (suggestion jane@gmail.com) |
| 12 | a no-reply address | noreply@smithplumbing.com.au | suppressed 0 | – | no_reply |
| 13 | DNS timeout | info@smithplumbing.com.au | unknown 15 | high 85 | domain_match, role, dns_failed |
| 14 | a parked / for-sale domain | sales@smith-plumbing-deals.com | risky 15 | high 77 | name_match, role, parked_domain |
| 15 | the domain does not exist | info@smithplumbing.com.au | invalid 0 | – | domain_not_found |
| 16 | typed on its own (no company), mailbox not tested | mia.chen@brightdental.com.au | unverified 30 | – | mx_ok, mailbox_not_checked |

Example 10: the score says the mailbox probably exists; the business match says it is not the company's address.
Example 14: the name fits, but a parked domain makes the email risky. The two numbers answer different questions.

---

## 9. On the website

- **Admin › Email verifier**: Verify (one email or a list, with the score table, the business match table and the
  step marks), Database emails (filters by keyword, category, place, email status and **business match**; a Match
  column), Overview (status and business match totals), How it works (these rules, one check live step by step).
- **Companies**: the filters "Email check" and "Business match"; the Email column's hover shows status, score and
  match; the company page shows both for every email.
- **CSV**: the Companies export adds `business_match`, `match_score`; a verified list adds `mailbox_check`
  (accepted / rejected / catch_all / unknown / no_connect / blocked / not_probed / not tested), `business_match`,
  `match_score`.
- **Admin › Email verifier, top of the page**: what the mailbox check does on the checker's machine (`smtp_mode`),
  the IP self test with the server's own words, the paused / blocked mail servers, and, when the self test says
  blocked, "Our checker's IP is blocked by mail servers … not about any mailbox".

---

## 10. Unclear or open points

1. **From the home PC the mailbox check is only trustworthy for Google-hosted domains.** The home IP is on the
   Spamhaus PBL, so most other mail servers refuse it (Hostinger: `550 5.7.1 ... blocked using Spamhaus`); their
   emails stay unknown "not probed from this IP". Port 25 from this PC is also unstable (on 25 and 26 Dec 2026 the
   Gmail and Hostinger greetings each timed out at some times and arrived at others; why: not clear). Proton VPN
   resets every port-25 connection. The checker identity is your own domain and a real mailbox on it. Real
   checks for all domains need a server with a clean IP, outgoing port 25 and reverse DNS (engine/deploy/README.md).
   Google Workspace domains (MX `aspmx.l.google.com`) were not tested live from this IP; only gmail.com was.
2. **Domains with only an A address are never asked** by the mailbox check (`smtp_phase` takes only `ok` domains), so
   they stay unverified (25) even when the check is on, although RFC 5321 allows mail to the A address.
3. **Foursquare, RenderSEO and plain `overture` labels give 0 points**, but they count as the Overture family for
   agreement.
4. **"Asked again after 12 hours" really means "on the next run after 12 hours".** A run happens when:
   - the email checker finds never-checked emails (it looks every 5 minutes, and starts nothing when there are none);
   - an admin asks for a check on the website;
   - the worker finishes a collect job while the email checker is not running;
   - someone runs email_validate.py by hand.

   If no run happens, nothing is asked again. The unreachable streak counts **runs**, so it also depends on runs
   happening.
5. **Typed emails are never compared with other emails for sharing.** With a company given, their step 11 is always
   ✓. The website instead shows how many businesses in the database have the same address, as a note.
6. **`has_a` is set to true for every domain with MX records** without asking for an A address (dns_lookup.py). It is
    stored only, and no rule uses it.
7. **The website crawl's "parked domain" result cannot be used by the email check yet.** The crawler
    (google_area.py) sees parked pages, but saves them as `enrich_status = 'failed'` with the detail "parked domain"
    kept nowhere, and the `businesses.enrich_status` check does not allow `parked`. Using it needs, together: an SQL
    change that allows `parked`, the crawler saving it, and the email check turning "own domain + parked site" into
    `parked_domain`. Step 4 still finds parked domains from DNS (`PARKED_MX`).
8. **The one-letter rule does not know which side is misspelt.** In 3 of the 7 real cases the website is the odd
    one (site bigriverdistlling.com.au, email bigriverdistilling.com.au), so the suggested fix points to the misspelt
    domain. (Hyphen-only, plural-s, digit-at-the-end and short-name differences are skipped by the guard.)
9. **`dns_broken` is never produced.** A DNS server failure is `dns_failed` (unknown). The step rules, word lists and
   website still know `dns_broken` and other old reasons, for old results.
10. **A template address can show "throw-away service".** `you@yourdomain.com` is invalid as it should be, but its
    main reason is `disposable`, because `yourdomain.com` is also in the community list and step 3 checks the list
    before the template rules.
11. **No second DNS resolver.** A timeout is asked again on the same DNS servers (`EMAIL_DNS_SERVERS`, else the
    Windows ones) on the next run after 12 hours.
