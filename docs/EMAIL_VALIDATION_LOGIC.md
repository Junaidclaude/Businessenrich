# Email validation logic (rules v3)

Written from the code on 24 December 2026, and updated the same day for rules version 3 (`ALGO_VERSION = 3`). Nothing
here is a plan: it describes what the code does. Where the code is unclear or two files disagree, section 9 says so.
The v3 results were saved on 24 December 2026 (section 0).

Files read:

| File | What it does |
|---|---|
| [engine/email_rules.py](../engine/email_rules.py) | all rules: cleaning, stages 1–4 and 8–10, the score, the status, the step results, the word lists |
| [engine/email_validate.py](../engine/email_validate.py) | the run: reads the emails, asks DNS, scores, picks the best email, saves |
| [engine/dns_lookup.py](../engine/dns_lookup.py) | the DNS questions behind stages 5–6 |
| [engine/email_evidence.py](../engine/email_evidence.py) | where the crawler found an email on a page (mailto / text / JSON-LD, contact page, "site by" credit) |
| [engine/email_smtp.py](../engine/email_smtp.py) | the optional mailbox question behind stage 7 (off today) |
| [engine/sql/email_check_1.sql](../engine/sql/email_check_1.sql) … [email_check_4.sql](../engine/sql/email_check_4.sql) | the tables, allowed values and views |
| [email_check_5.sql](../engine/sql/email_check_5.sql), [email_check_6.sql](../engine/sql/email_check_6.sql) | run on 24 Dec 2026: the `email_events` table + status `suppressed`; the rename `valid_emails` → `likely_good_count` |

The website shows the same steps, points and words from [web/lib/emailSteps.ts](../web/lib/emailSteps.ts) and
[web/lib/emailCheck.ts](../web/lib/emailCheck.ts). A cross-check on 24 December 2026 found them identical to the engine.

Signs used for step results (the same as on the website):

| Sign | Result | Meaning |
|---|---|---|
| ✓ | pass | the stage is fine |
| ! | warning | it costs points or limits the score, but is not a fail |
| ✕ | fail | stages 1–7: the email is **invalid**. Stage 10: points only (it never makes an email invalid) |
| ? | unknown | DNS (or the mail server) gave no answer |
| – | not reached | an earlier stage failed, so this one was not looked at |
| ○ | not tested | stage 7 (no mailbox test), or stages 9–10 for an email typed without a company |
| … | waiting | the domain has not been asked yet |

---

## 0. What changed in rules v3

1. **Domain one letter away** (stage 2, warning): the email's domain is one edit away from the company website's
   domain (`near_site_domain`) or from a big provider (`near_provider_domain`). It costs **−25**, a fix is suggested,
   and it is never invalid on its own. One edit = one letter added, removed, changed, or two letters next to each
   other swapped. **Guard:** for the website's domain, versions a business often owns are not flagged: only a hyphen,
   a plural s or a digit at the end of the name differs, or the name is under 5 letters (`owned_variant`).
2. **`website_old` (the old Google scraper's site crawl) now gives +5**, like `website`, except when the email's domain
   is another organisation's (`rel` = other): that old crawl kept every address on the page (partners, font makers).
3. **Email events** (`email_events`, email_check_5.sql): a hard bounce → **invalid, score 2** (`hard_bounce`, stage 7);
   unsubscribed or a spam complaint → **suppressed, score 0** (never used again). Nothing sends email.
4. **Daily refresh**: once a day the email checker asks DNS again for domains older than 30 days (at most 1,500) and
   for no-answer domains. Switch it off with `EMAIL_DAILY_REFRESH=off` in engine/.env, then restart the checker.
5. **Website and CSV**: every likely_good email says **"mailbox untested"** (CSV column `mailbox_tested` = false)
   until a mailbox check says accepted; an unknown email's score is marked **provisional**.

Saved on 24 December 2026 (offline, the kept DNS answers; report data/reports/email_check_20261224_200632.csv),
compared with the v2 results before it:

| Change | Emails |
|---|---|
| deliverable_unverified → likely_good (website_old +5: free mail found on its own site) | 20 |
| likely_good → deliverable_unverified (domain one letter away) | 5 |
| deliverable_unverified → risky (domain one letter away) | 1 |
| score up, same status (website_old +5) | 1,763 |
| score down, same status (domain one letter away) | 1 |
| unchanged | 14,896 |

All 16,686 rows were rewritten because the rules version changed (database 228.0 → 228.5 MB). Backups:
data/backups/*_before_v3_20261224_200504.csv and email_check_before_20261224_200632.csv.

---

## 1. The whole run, in order

**A. Collected emails** (`check_emails` in email_validate.py):

1. **Read.** Every business that is not merged into another one and has an email (`businesses.email` or
   `businesses.emails`). Each different address (trimmed, lower case) is one *pair* (business + email). The one in
   `businesses.email` is the *primary* email.
2. **Read the proof for each pair:**
   - `field_sources` rows for the fields `email` / `emails`, turned into *source labels*. See "Evidence" in section 3.
   - `email_evidence` rows from the crawler (one row per business + email).
   - `people` rows (`is_person = true`, not a duplicate): first and last names found on the business's website.
   - The business's suburb and city.
3. **Stages 1–4 and the facts for 8–10**, with no internet (`analyse`), one pair at a time. The first hard fail stops
   the checks for that email.
4. **Stage 10 (sharing)** for all pairs together (`apply_sharing`): who else has the same address.
5. **Stages 5–6: DNS** for every domain that has no hard fail and needs asking (section 4.4). Each domain is asked
   once per run.
6. **Stage 7: mailbox.** Only with `--level smtp` and when port 25 is open. It is off today (section 3, stage 7).
7. **Score and status** for every pair (`score`, section 4).
8. **Best email per business** (section 6).
9. **Save.** Only new or changed rows are written, and nothing is written above 390 MB (section 7).

**B. Typed or uploaded emails** (Admin › Email verifier, `run_emails_job`). The same rules run, but:
- No sources, evidence, people, suburb or sharing are used.
- `business` = a company name or website was given. Without one, the email is judged "on its own" (start 50, and
  stages 9–10 are "not tested").
- `published = False` (nobody published it): the score is at most 69 (section 4.2).
- The result goes to `email_verify_items`, not `email_checks`.

---

## 2. Two scoring modes

| Mode | When | Start | Uses stages |
|---|---|---|---|
| **Company email** (`business = True`) | every collected email; a typed email with a company name or website | **40** | 1–10 + evidence |
| **Email on its own** (`business = False`) | a typed / uploaded email with no company and no website | **50** | 1–8 only |

---

## 3. The ten stages

Stages 1–7 are **must-pass**: a fail there makes the email **invalid**, and the later stages are "not reached".
Stages 8–10 only add or take away points. They never make an email invalid.

The code does NOT run the stages in their display order. The real order is in section 4.1.

### Before stage 1: cleaning (`clean`)

The address is: trimmed; `mailto:` removed; anything after `?` removed; `%xx` codes decoded; zero-width spaces
removed; leftover page code at the start (`u003c`, `x3c`, `&gt;`, `&lt;`) removed; quotes, brackets, commas and
similar removed from both ends; a trailing dot removed; lower case.
If this changed anything, the reason `fixed_format` is added (**0 points**, shown only).

### Stage 1: Format

**Rule** (`form`, in this order):
1. Exactly one `@`, else `bad_format`.
2. *(here the code runs stage 2, spelling, before the rest of stage 1)*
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

**Points:** none. A fail → invalid, score **0**.
**Result:** pass, or fail (`bad_format`, `file_name`, `glued_text`).

### Stage 2: Spelling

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

3. **(rules v3)** Otherwise, if the domain is **one edit away** from the company website's domain (or its main part),
   and they are not the same → `near_site_domain`. For a domain that is neither free mail nor the website's: one
   edit away from a big provider in `BIG_PROVIDERS` → `near_provider_domain`. Both put the fix in the suggestion.
   Rules 1–2 are checked first, so a typo already in `TYPO` (gnail.com) stays a hard fail.
   **Guard** (website rule only): not flagged when the two names differ only by a hyphen, a plural s or a digit at the
   end, or when a name is shorter than 5 letters (`owned_variant`, `NEAR_MIN_NAME`). The same name with another
   ending is already a domain match, so it never gets here.

- `BIG_PROVIDERS` (12), email_rules.py: gmail.com, outlook.com, outlook.com.au, hotmail.com, hotmail.com.au,
  yahoo.com, yahoo.com.au, icloud.com, bigpond.com, bigpond.net.au …

**Points:** rules 1–2: none, a fail → invalid, score **0**. Rule 3: **−25** (`NEAR_PENALTY`), never invalid.
**Result:** pass, warning (`near_site_domain` / `near_provider_domain`; stage 9 also warns for `near_site_domain`),
or fail (`typo_domain`).

In the real data (24 Dec 2026) rule 3 found 19 emails without the guard, all `near_site_domain`; the guard leaves
**7** (the 12 others differed by a hyphen, a plural s, a digit at the end, or were short names such as ava / ama).
In 3 of the 7 the website is the misspelt one (section 9).

### Stage 3: Blocklists

**Rule** (in this order):
1. `third_party_known` if any of these:
   - the whole address is in `THIRD_PARTY_EMAILS`;
   - the domain is in `THIRD_PARTY_DOMAINS`;
   - the domain's organisation part is in `THIRD_PARTY_DOMAINS`.
2. `disposable` if the domain is exactly in `DISPOSABLE`.

**Lists:**
- `THIRD_PARTY_EMAILS` (4), email_rules.py: impallari@gmail.com, julieta.ulanovsky@gmail.com, aajohan@gmail.com,
  wweeiihhuuaanngg@gmail.com
- `THIRD_PARTY_DOMAINS` (25), email_rules.py: sentry.io, ingest.sentry.io, sentry.wixpress.com,
  sentry-next.wixpress.com, wixpress.com, latofonts.com, impallari.com, typemade.mx, rfuenzalida.com, sansoxygen.com …
- `DISPOSABLE` (56), email_rules.py: mailinator.com, guerrillamail.com, guerrillamail.net, sharklasers.com, grr.la,
  10minutemail.com, 10minutemail.net, tempmail.com, temp-mail.org, tempmailo.com …

**Points:** none. A fail → invalid, score **0**.
**Result:** pass, or fail.

### Stage 4: Not a template

**Rule** (in this order; the company match from stage 9 is worked out just before, because rule 1c needs it):
1. `placeholder` if any of these:
   - (a) the domain is in `PLACEHOLDER_DOMAINS`;
   - (b) the part before `@` is in `PLACEHOLDER_LOCAL_ALWAYS`;
   - (c) the part before `@` is in `PLACEHOLDER_LOCAL_WEAK`, and the email domain is **not** the company website;
   - (d) the part before `@` (letters and digits only) contains a word from `PLACEHOLDER_IN_LOCAL`.
2. `no_reply` if any of these:
   - the part before `@` is in `NO_REPLY`;
   - its first two pieces joined are in `NO_REPLY` (`no.reply@`);
   - it starts with `noreply` or `no-reply`.

**Lists:**
- `PLACEHOLDER_DOMAINS` (25), email_rules.py: example.com, example.org, example.net, example.edu, example.com.au,
  mysite.com, domain.com, yourdomain.com, your-domain.com, yourdomain.com.au …
- `PLACEHOLDER_LOCAL_ALWAYS` (27), email_rules.py: example, yourname, your.name, your_name, yourmail, youremail,
  your.email, your-email, your_email, your …
- `PLACEHOLDER_LOCAL_WEAK` (19), email_rules.py: name, email, user, test, testing, test123, abc, abc123, xyz, xxx …
- `PLACEHOLDER_IN_LOCAL` (4), email_rules.py: placeholder, yourname, youremail, loremipsum
- `NO_REPLY` (13), email_rules.py: noreply, no-reply, no_reply, donotreply, do-not-reply, do_not_reply, dontreply,
  mailer-daemon, mailerdaemon, postmaster …

**Points:** none. A fail → invalid, score **0**.
**Result:** pass, or fail (`placeholder`, `no_reply`).

### Stage 5: Domain works (DNS)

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

**Result and points:**

| DNS answer | Reason | Stage 5 | Points | Effect |
|---|---|---|---|---|
| ok, no_mx | – | ✓ pass | (see stage 6) | – |
| nxdomain | `domain_not_found` | ✕ fail | – | **invalid, score 2** |
| parked | `parked_domain` | ✕ fail | – | **invalid, score 2** |
| error / servfail | `dns_failed` | ? unknown | 0 | status **unknown** |
| unreachable (streak above) | `unreachable_domain` | ! warning | 0 | score at most **49**, so **risky**. Never invalid |
| not asked yet | `dns_not_checked` | … waiting | 0 | status **unknown** |

`dns_broken` (a fail in stage 5) is still in the step rules and the word lists, but no rules-v2 code produces it
(section 9).

### Stage 6: Mail server

**Rule:** the same DNS answer as stage 5.

| DNS answer | Reason | Stage 6 | Company email | Email on its own |
|---|---|---|---|---|
| ok (MX records) | `mx_ok` | ✓ pass | **+15** | **+15** |
| no_mx (only an A / AAAA address; RFC 5321 §5.1 "implicit MX": mail may still arrive) | `no_mx` | ! warning | **−10** | **−5** |
| null_mx | `null_mx` | ✕ fail | invalid, score 2 | invalid, score 2 |
| no_mail | `no_mail_server` | ✕ fail | invalid, score 2 | invalid, score 2 |
| error / servfail / unreachable | (stage 5 reason) | ? unknown | 0 | 0 |
| not asked yet | `dns_not_checked` | … waiting | 0 | 0 |

`MX_PROVIDERS` (34) in email_rules.py names the mail provider for display only (no points). First 10: google.com→Google,
googlemail.com→Google, outlook.com→Microsoft, hotmail.com→Microsoft, zoho.com→Zoho, zoho.com.au→Zoho, zoho.eu→Zoho,
yahoodns.net→Yahoo, icloud.com→Apple iCloud, secureserver.net→GoDaddy …

### Stage 7: Mailbox (SMTP), **off today**

**Rule** (email_smtp.py, only with `--level smtp`):
1. Ask the domain's mail server (the best one, or the second best if the first does not answer) "would you take mail
   for this address?". No message is sent.
2. Ask the same about one made-up address on the same domain, to find servers that say yes to everything.

It needs outgoing port 25 and `EMAIL_CHECK_HELO` / `EMAIL_CHECK_FROM` in engine/.env. Neither is there today (port 25
is blocked on this network), so the stage is skipped. All 16,686 saved results have an empty mailbox result
(checked 24 Dec 2026).

**Lists:** the "user unknown" phrases in `_user_unknown`, email_smtp.py: 5.1.0, 5.1.1, 5.1.10, 5.4.1, user unknown, no
such user, unknown user, does not exist, unknown recipient, recipient not found …

| Mailbox answer | Reason | Stage 7 | Company | On its own | Other effect |
|---|---|---|---|---|---|
| (not tested) | – | ○ not tested | 0 | 0 | – |
| accepted (and the made-up address was not also accepted) | `mailbox_ok` | ✓ pass | **+15** | **+15** | lifts the free-mail cap and the typed cap (section 4.2) |
| accepted, but the made-up address was accepted too (the server takes everything) | `accept_all` | ! warning | **−5** | **−10** | – |
| unknown (greylisting, blocked, timeout…) | `smtp_unknown` | ? unknown | 0 | 0 | – |
| rejected ("user unknown") | `mailbox_not_found` | ✕ fail | – | – | **invalid, score 2** |
| **(rules v3)** an email to it bounced hard (`email_events`) | `hard_bounce` | ✕ fail | – | – | **invalid, score 2** |

**Email events (rules v3, `email_events`):** matched by address on every business. `hard_bounce` fails stage 7 (above).
`unsubscribed` or `complaint` → status **suppressed**, score 0, every stage "not reached": nothing else counts, and
it wins over a hard bounce. `sent` and `soft_bounce` change nothing.

### Stage 8: Looks real

**Rule** (`looks_random`, on the part before `@` without `. _ + -`): random if any of these:
1. 16+ characters, all hex (0-9, a-f);
2. 8+ digits and at most 2 letters;
3. 7+ consonants in a row;
4. 2+ digits, 5+ letters with no vowel at all (a e i o u y), and at least 2 "letter → digits → letter" switches
   (`xq7zkw9p`).

It counts only when the email does **not** carry the company name (name level 0) and does **not** carry a person's
name (stage 9).

| Result | Reason | Company | On its own |
|---|---|---|---|
| ! warning | `random_looking` | **−15** | **−20** |
| ✓ pass | – | 0 | 0 |

### Stage 9: Fits the company (company emails only; "not tested" on its own)

**9a. The company's own website** (`own_site`):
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

**9b. How the email domain relates to the website** (`rel`):

| rel | When |
|---|---|
| `no_website` | no own website, and not free mail |
| `free` | the email domain is in `FREE` (with or without a website) |
| `match` | the same domain; or one is a subdomain of the other; or the same organisation part; or the same name part with another ending (website name part 4+ letters, not a generic word, neither a public-body domain: `zambrero.com` for `zambrero.com.au`) |
| `other` | anything else |

- `FREE` (101), email_rules.py: gmail.com, googlemail.com, hotmail.com, hotmail.com.au, hotmail.co.nz, hotmail.co.uk,
  outlook.com, outlook.com.au, outlook.co.nz, live.com …

**9c. Does the email carry the company name?** Name level 2 = clearly, 1 = partly, 0 = no.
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

**9d. A person's name** (`named_match`):
- the first or last name of a person found on the business's site (`people` table);
- the name has 3+ letters and is not in `ROLE`, `GENERIC` or `STOP`;
- it is a piece of the part before `@`, or that part starts with it, or (5+ letters) it is anywhere in it.

**9e. Points** (exactly one line of the first table, then 9d on top):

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
| **plus**: a person's name from 9d | `named_match` | **+15** (always, no cap) |

**9f. The free-mail cap.** A free-mail address of a company gets **at most 69** (reason `free_not_on_site`), so it is
never "likely good", unless one of these is true:
- it was found on the company's **own** website. That means:
  - the source label `website` (the crawler) or `website_old` (the old Google scraper's site crawl); or
  - an `email_evidence` row whose page is on the company's own website. Facebook, Wix or link pages don't count, and a
    company with no own website never passes this test;
- or a mailbox check said `accepted`.

The cap is applied after the score is kept between 0 and 99 (section 4.2). The reason is added only when the cap
actually lowers the score.

**Result:**

| Stage 9 | When |
|---|---|
| ○ not tested | email on its own |
| ! warning | `free_not_on_site` is there (even with a name match) |
| ✓ pass | `domain_match`, `name_match`, `site_name_match`, `free_name_match` or `named_match` is there |
| ! warning | else `name_partial`, `free_name_partial`, `other_domain`, `no_website` or `free_email` is there |
| ✓ pass | else |

### Stage 10: Not shared (company emails only; "not tested" on its own)

**Rule** (`apply_sharing`, over **all** collected pairs at once; typed emails are never compared):
1. Group the pairs by cleaned address (hard fails left out).
2. `businesses` = how many businesses have it.
3. `organisations` = those businesses joined into groups when they have the same website organisation part or the same
   *brand key* (the first distinctive word of the name). Then `organisations` = the larger of that number and the
   number of different websites the address was seen on (`email_evidence`).
4. Fewer than 2 businesses and fewer than 3 organisations → not shared.
5. Else, the first rule that fits:

| Rule (in this order) | Share rule | Reason | Points | Stage 10 |
|---|---|---|---|---|
| rel = match | chain | `chain` | 0 | ✓ pass |
| name level 2 | shared_owner (its own name is in the email) | `shared_owner` | 0 | ✓ pass |
| 3+ organisations | third_party | `third_party_shared` | **−50** | ✕ fail |
| exactly 2 organisations | shared_unrelated | `shared_unrelated` | **−10** (**0** when rel = other: the domain is already not the company's) | ! warning |
| 3+ businesses and rel = other | shared_other_domain | `shared_other_domain` | **−15** | ! warning |
| else | chain | `chain` | 0 | ✓ pass |

6. **"Site by / designed by" credit**: the crawler marked the address as a web designer's credit, rel is not `match`,
   and the name level is below 2 → reason `footer_credit`, and the sharing points become **at most −40** in total.
   Example: shared_unrelated −10 → −40; third_party −50 stays −50. Stage 10 = ✕ fail.

How the crawler decides "credit" (`credit_for`, email_evidence.py). Either:
- the address comes within 80 characters after a credit phrase, with no other address in between; or
- the name after the phrase (its first 4 words) is part of the address: the joined name if 5+ characters, or any word
  of 4+ letters that is not in `CREDIT_STOP`.

- Credit phrase (`CREDIT_RE`, email_evidence.py) = one of these words, then optionally "and <word>", then "by":
  site, website, web site, web design, designed, design, developed, development, built, created …
  (also made, powered, hosted, maintained, managed, seo, marketing).
- `CREDIT_STOP` (22), email_evidence.py: agency, and, creative, design, designs, digital, group, ltd, marketing,
  media …

### Points that belong to no stage

These are added for company emails only. The website shows them without a step number.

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
   | website_old (rules v3), unless the email's domain is another organisation's | `found_on_website` | +5 |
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

Only `role` adds a reason (`role`, 0 points).

- `ROLE` (119), email_rules.py: info, information, admin, administration, administrator, office, contact, contactus,
  enquiries, enquiry …

---

## 4. From stages and points to the final status

### 4.1 The order the rules run in

`analyse` (no internet), for each email. It stops at the first hard fail:

1. clean
2. one `@` (stage 1)
3. spelling (stage 2)
4. the rest of the format checks (stage 1)
5. known third party, then throw-away (stage 3)
6. free mail and `rel` (stage 9a–b)
7. placeholder, then no-reply (stage 4)
8. company name level, then website name (stage 9c)
9. person's name (9d)
10. branch
11. random (stage 8)
12. kind

Then:

13. sharing, over all pairs (stage 10)
14. DNS (stages 5–6)
15. optional mailbox (stage 7)
16. `score`

Because spelling runs before the rest of stage 1, an address with both a bad part before `@` and a misspelt domain fails
at stage 2 (`typo_domain`), and stage 1 shows ✓.

### 4.2 `score`: the exact order

0. **(rules v3) Suppressed?** An `unsubscribed` or `complaint` event → status **suppressed**, score **0**, reasons =
   those events. Nothing else is looked at.
1. **Hard fail?** Checked in this order:
   - (a) a stage 1–4 fail from `analyse` → score **0**;
   - (a2) **(rules v3)** a `hard_bounce` event → score **2**;
   - (b) DNS `nxdomain` / `parked` / `null_mx` / `no_mail` → score **2**;
   - (c) mailbox `rejected` → score **2**.

   → status **invalid**. The reasons are only that one code (plus `fixed_format`). Nothing else is scored, and DNS is
   not even asked for (a).
2. **Add the points**: company mode (start 40) or on-its-own mode (start 50), with every line from section 3.
   - Company: stage 9 + named_match + branch + evidence + random + sharing (worst one, credit) + stage 6 + stage 7.
   - On its own: random (−20) + stage 6 (+15 / −5) + stage 7 (+15 / −10). `free_email` and `role` are shown, no points.
   - Both (rules v3): a domain one letter away → **−25** (added before the DNS points).
3. **Keep it between 0 and 99.**
4. **Free-mail cap**: company mode, free mail, not on its own website, mailbox not `accepted`, score above 69 → **69**
   + `free_not_on_site`.
5. **DNS decides the status:**
   - not asked yet, or no answer (error / servfail) → **unknown**. The score from step 4 is kept and shown, but it
     does not decide anything.
   - otherwise:
     - if the domain is unreachable, the score becomes at most **49**;
     - then **likely_good** if the score is **70 or more**, **deliverable_unverified** if **50–69**, **risky** if
       **below 50**.
6. **Typed cap**: typed / uploaded (`published = False`), mailbox not `accepted`, score above 69 → **69** +
   `unpublished`; a likely_good becomes deliverable_unverified. (For an unknown email the score is capped, the status
   stays unknown.)

### 4.3 The statuses

| Status | Exact condition | Meaning |
|---|---|---|
| **invalid** | a hard fail in stages 1–7 (score 0 or 2) | do not use |
| **unknown** | no hard fail, and DNS gave no answer or was not asked yet | asked again later; never invalid because of that |
| **likely_good** | score 70+ after all caps | format, domain and mail server are fine and it fits the company. **The mailbox itself is not tested**, so nothing is ever called "verified" |
| **deliverable_unverified** | score 50–69 after all caps | the domain takes mail, but there is little proof it is this company's address (every free-mail address not on the company's own website, and every typed address, ends here or lower) |
| **risky** | score below 50, or an unreachable domain | probably not this company's own address |
| **suppressed** (rules v3) | an `unsubscribed` or `complaint` event | never email it again, whatever the checks say |

The website shows every likely_good email with **"mailbox untested"**, and the CSV exports have `mailbox_tested`
(true only when a mailbox check said accepted). An unknown email's score is shown as **provisional**.

Steps 8–10 never cause invalid: a ✕ in stage 10 only costs points.

### 4.4 Every number

| Number | Value | Where |
|---|---|---|
| start, company email | 40 | `score` |
| start, email on its own | 50 | `score` |
| likely good from | 70 | `GOOD_FROM` |
| deliverable from | 50 | `DELIVERABLE_FROM` |
| score range | 0–99 (the database allows 0–100) | `score` / email_check_1.sql |
| hard fail score | 0 (stages 1–4), 2 (DNS / mailbox) | `score` |
| free-mail cap | 69 | `FREE_OFF_SITE_MAX` |
| typed cap | 69 | `UNPUBLISHED_MAX` |
| unreachable cap | 49 | `DELIVERABLE_FROM - 1` |
| source + page evidence cap | 12 | `score` |
| all evidence cap | 20 | `score` |
| sharing with a "site by" credit | at most −40 | `score` |
| a definite DNS / mailbox answer is used for | 30 days | `FRESH_DAYS` |
| no DNS answer: asked again after | 12 hours | `NO_ANSWER_RETRY_HOURS` |
| unreachable: no answer on | 5 runs over 14+ days | `UNREACHABLE_RUNS`, `UNREACHABLE_DAYS` |
| unreachable domain asked again every | 30 days | `is_fresh` |
| DNS waits per try | 3 s, then 8 s | `TIMEOUTS` (dns_lookup.py) |
| DNS questions per second | 25 | `RATE` (dns_lookup.py) |
| automatic look for never-checked emails | every 5 minutes | `AUTO_EVERY` |
| old domains re-asked per automatic run | at most 1,500 | `AUTO_REFRESH_MAX` |
| nothing written above | 390 MB | `SIZE_GUARD_MB` |
| mailbox check | 5 addresses per connection, 3 s between connections to one server | email_smtp.py |
| domain one letter away | −25 | `NEAR_PENALTY` |
| daily refresh (rules v3) | once per 24 hours | `DAILY_REFRESH_HOURS`; off with `EMAIL_DAILY_REFRESH=off` |

**Which domains are asked in a run** (`check_emails`):
- Mode **all**: every domain.
- Mode **new**:
  1. first, never-asked domains and no-answer domains whose 12 hours are over;
  2. then domains older than 30 days, oldest first (the automatic run takes at most 1,500 of these).
- **Daily refresh** (rules v3): when no DNS run (new or all) finished in the last 24 hours, the email checker starts one
  by itself, even when there are no never-checked emails. It saves its results like any run.

---

## 5. What the step results mean together

- A fail in stages 1–7 → **invalid**. The stages after it show "not reached" (–).
- Exception: when the fail is in a later stage (5, 6 or 7), stages 5 and 6 before it show ✓.
- Stage 5 or 6 "?" (unknown) or "…" (waiting) → **unknown** status. The one exception: an unreachable domain
  (stage 5 "!") is **risky**.
- Warnings (!) in stages 6, 8, 9 and the ✕ in stage 10 only change points; the status then comes from the score.

---

## 6. Which email is shown for a company

Each business gets one best email (`best`, saved in `email_best`). Order:
1. the status, ranked likely_good > deliverable_unverified > unknown > risky > invalid > suppressed;
2. then the higher score;
3. then the primary email.

`email_best.valid_emails` counts the business's **likely_good** emails (the name is from rules v1).
email_check_6.sql renamed it to `likely_good_count` (24 Dec 2026); the engine finds either name by itself.
A business with no email left gets status `none`.

---

## 7. What is saved where (SQL)

| Table / view | One row per | Notes |
|---|---|---|
| `email_checks` (email_check_1.sql) | business + email (`unique (business_id, raw_key)`) | status, score, reasons, kind, free, `domain_rel`, sharing counts, sources, suggestion, DNS status, provider, mailbox result, level, `algo_version`, previous status / score. Allowed statuses (email_check_3_2.sql): likely_good, deliverable_unverified, risky, unknown, invalid, and the old `valid` |
| `email_best` | business | best email (section 6); statuses as above plus `none` |
| `email_domains` | domain | DNS status (`''`, ok, no_mx, null_mx, nxdomain, no_mail, parked, servfail, error), MX hosts, mailbox status, and (email_check_4.sql) `dns_fail_runs` / `dns_fail_since` for the unreachable streak |
| `email_evidence` (email_check_3_2.sql) | business + email | best page URL, method (mailto / text / jsonld), page type (contact / about / footer / other), every method and page type, number of pages, only-in-footer, credit, 120 characters of context, first / last seen. **Empty today**: the crawler fills it on its next website visits |
| `email_verify_jobs`, `email_verify_items` (email_check_2.sql) | job / typed email | typed and uploaded checks; item statuses: pending + the statuses above |
| `email_check_runs` | run | progress and counts, shown live on the website |
| `email_events` (email_check_5.sql, run 24 Dec 2026) | event | address, event (sent / hard_bounce / soft_bounce / complaint / unsubscribed), when, note; add-only (a trigger refuses changes); admins read. email_check_5.sql also allows the status `suppressed` in the three status checks and adds a `suppressed` count to `email_check_progress` |
| `email_check_progress` (view) | – | totals per status; `unknown` = `needs_retry`; `domains_failed` counts error + servfail |
| `email_check_provider_counts`, `email_check_reason_counts` (views) | provider / reason | for the admin page |

A local copy of the DNS answers is kept in `engine/state/email_dns_cache.json`. The newer answer wins when it and the
database differ.

---

## 8. Ten examples

Made-up addresses, scored by the real functions (`analyse` → `apply_sharing` → `score` → `steps`). The DNS answer is
given by hand: nothing was looked up, read from or saved to the database. Company: "Bluegum Bakery", website
bluegumbakery.com.au, suburb Bondi.

Steps are written in order 1 to 10 with the signs from the top of this file.

| # | Email | Proof given | DNS | Steps 1–10 | Score | Status | How the score was made |
|---|---|---|---|---|---|---|---|
| 1 | sarah@bluegumbakery.com.au | crawler + Uberall, contact page, person "Sarah Nguyen" on the site | ok | ✓ ✓ ✓ ✓ ✓ ✓ ○ ✓ ✓ ✓ | 99 | likely_good | 40 + 30 domain + 15 person + 20 evidence (8 + 5 + 5 = 18 → 12, + 10 two families = 22 → 20) + 15 MX = 120 → kept at 99 |
| 2 | bluegumbakery@gmail.com | Facebook only | ok | ✓ ✓ ✓ ✓ ✓ ✓ ○ ✓ ! ✓ | 69 | deliverable_unverified | 40 + 22 free mail with the name + 3 Facebook + 15 MX = 80 → free-mail cap **69** |
| 3 | bluegumbakery@gmail.com | crawler found it on the contact page | ok | ✓ ✓ ✓ ✓ ✓ ✓ ○ ✓ ✓ ✓ | 87 | likely_good | 40 + 22 + 5 website + 5 contact page + 15 MX = 87 (on its own website: no cap) |
| 4 | hello@pixelfoxstudio.com.au | crawler, "site by" credit in the footer | ok | ✓ ✓ ✓ ✓ ✓ ✓ ○ ✓ ! ✕ | 10 | risky | 40 − 10 other domain + 5 website − 40 credit + 15 MX = 10 |
| 5 | orders@bluegumbakery.com.au | Facebook | unreachable | ✓ ✓ ✓ ✓ ! ? ○ ✓ ✓ ✓ | 49 | risky | 40 + 30 + 3 = 73 → unreachable cap **49** |
| 6 | info@bluegumbakery.com.au | Facebook | error (no answer) | ✓ ✓ ✓ ✓ ? ? ○ ✓ ✓ ✓ | 73 | unknown | 40 + 30 + 3 = 73, but no DNS answer → unknown (asked again after 12 h) |
| 7 | info@bluegumbakery.con | Facebook | not asked | ✓ ✕ – – – – – – – – | 0 | invalid | `typo_domain`, suggestion info@bluegumbakery.com |
| 8 | noreply@bluegumbakery.com.au | Facebook | not asked | ✓ ✓ ✓ ✕ – – – – – – | 0 | invalid | `no_reply` |
| 9 | info@bluegumbakeryy.com.au | Facebook | nxdomain | ✓ ✓ ✓ ✓ ✕ – – – – – | 2 | invalid | `domain_not_found` |
| 10 | sam.lee@gmail.com | typed, no company | ok | ✓ ✓ ✓ ✓ ✓ ✓ ○ ✓ ○ ○ | 65 | deliverable_unverified | on its own: 50 + 15 MX = 65 (below the typed cap of 69) |

Reason codes the engine gave:
1. domain_match, named_match, official_listing, found_on_website, contact_page, sources_agree, mx_ok
2. free_name_match, free_email, facebook_page, mx_ok, free_not_on_site
3. free_name_match, free_email, found_on_website, contact_page, mx_ok
4. other_domain, found_on_website, footer_credit, role, mx_ok
5. domain_match, facebook_page, role, unreachable_domain
6. domain_match, facebook_page, role, dns_failed
7. typo_domain
8. no_reply
9. domain_not_found
10. free_email, mx_ok

---

## 9. Unclear or inconsistent in the code

1. **Settled in rules v3:** `website_old` now gives +5 like `website`, except for another organisation's domain
   (section 0). The new crawler's `website` label still gets +5 for any domain, because its "site by" credit check
   catches designers (once `email_evidence` has rows).
2. **Foursquare, RenderSEO and plain `overture` labels give 0 points**, but they count as the Overture family for
   agreement.
3. **`dns_broken` is never produced any more.** Rules v2 turns a DNS server failure into `dns_failed` (unknown). The
   stage rules, word lists and website still know `dns_broken`, for old results. The same holds for the old reasons
   `two_sources`, `person_match` and `mailbox_not_checked`: they still have words but are never given.
4. **"Asked again after 12 hours" really means "on the next run after 12 hours".** A run happens when:
   - the email checker finds never-checked emails (it looks every 5 minutes, and starts nothing when there are none);
   - an admin asks for a check on the website;
   - the worker finishes a collect job while the email checker is not running;
   - someone runs email_validate.py by hand.

   If no run happens, nothing is asked again. The unreachable streak counts **runs**, so it also depends on runs
   happening.
5. **The dns_lookup.py comment says no-answer domains are asked "again next run"**; email_validate.py waits 12 hours.
   The 12-hour rule is what runs.
6. **The comment at the top of email_validate.py still says "Score 0-100 + valid / risky / invalid / unknown"** (rules
   v1 words). The code uses the v2 statuses and keeps the score at 0–99. The database still allows 100.
7. **Mailbox results from a verification service**: the rules lift the free-mail and typed caps when the mailbox result
   is `accepted`. The rules comment says such a result may come "from a verification service". But no code in the
   project saves a verification-service result today; only `--level smtp` writes one, and it is off. The design for
   one (vendor words → our four results, what to store) is in [EMAIL_PROVIDER_ADAPTER.md](EMAIL_PROVIDER_ADAPTER.md).
8. **No evidence yet.** `email_evidence` has 0 rows, so these cannot happen until the crawler visits websites again:
   - `contact_page`, `structured_data`, `footer_credit`;
   - "seen on many websites" sharing;
   - own-website proof from evidence pages.
9. **Typed emails are never compared with other emails for sharing.** With a company given, their stage 10 is always
   ✓. The website instead shows how many businesses in the database have the same address, as a note.
10. **`has_a` is set to true for every domain with MX records** without asking for an A address (dns_lookup.py). It is
    stored only, and no rule uses it.
11. **An unknown email still shows a score** (example 6: 73). Only the status counts; the score is what it would be once
    DNS answers. An unreachable domain gives no MX points either. Since rules v3 the website marks it **provisional**.
12. **The website crawl's "parked domain" result cannot be used by the email check yet.** The crawler
    (google_area.py) sees parked pages, but saves them as `enrich_status = 'failed'` with the detail "parked domain"
    kept nowhere, and the `businesses.enrich_status` check does not allow `parked`. Using it needs, together: an SQL
    change that allows `parked`, the crawler saving it, and the email check turning "own domain + parked site" into
    `parked_domain`. Stage 5 still finds parked domains from DNS (`PARKED_MX`).
13. **The one-letter rule does not know which side is misspelt.** In 3 of the 7 real cases the website is the odd
    one (site bigriverdistlling.com.au, email bigriverdistilling.com.au), so the suggested fix points to the misspelt
    domain. (Hyphen-only, plural-s, digit-at-the-end and short-name differences are skipped by the guard.)
