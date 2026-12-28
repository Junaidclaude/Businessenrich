# Final status (26 Dec 2026)

Honest state of the site, the engine and the email check. Numbers were read from the live database on 26 Dec 2026.
Nothing here is committed or deployed yet (see "What you must do by hand").

## 1. Numbers

| what | value |
|---|---|
| database size | **231.1 MB** of the 400 MB limit (58 %) |
| businesses | 36,276 active (AU 30,206, NZ 6,070); 36,450 rows with merged ones |
| locations | 20,297 (AU 18,559, NZ 1,738) |
| collect jobs | 8: 7 done, 1 cancelled; none open |
| possible duplicates (`business_merges`) | 184: 182 not decided, 1 accepted, 1 rejected |
| emails checked | **16,701** emails of 15,907 businesses, all with rules v6 |
| email status | verified **0** · unverified 15,987 (95.7 %) · invalid 643 (3.9 %) · unknown 50 · risky 17 · do not contact 4 |
| why invalid | domain does not exist 435 · known third-party address 107 · template placeholder 64 · null MX 13 · no mail server 13 · domain typo 7 · throw-away 4 |
| business match (usable emails) | high 10,361 · medium 4,925 · low 768 |
| best email per business | unverified 15,346 · invalid 492 · unknown 50 · risky 15 · do not contact 4 · no usable email 5; fits the business **high 9,886 (62.1 %)** |
| email domains | 9,283 looked up; 47 gave no DNS answer (unknown, asked again) |
| bounce / unsubscribe events | 0 (table ready, add-only) |
| website users | 2 accounts, 1 admin |

**Why 0 verified:** "verified" needs a mail server to accept the mailbox. That check only runs for emails you verify on
the website, never for the 16,701 in bulk, and from this PC it only gets trustworthy answers from Google (section 3).

## 2. What works (checked on 26 Dec 2026)

| part | how it was checked | result |
|---|---|---|
| email rules (engine) | `email_rules_test.py` | **253 checks pass** (227 before + new block / not-probed / breaker / self-test tests) |
| real cases | `email_cases_test.py` | 37 cases, 0 different |
| website = engine rules | Python vs TypeScript, every combination | 26,880 cases equal (steps, main reason, score, match) |
| re-score needed? | offline dry run of all emails | 16,701 of 16,701 unchanged: no re-score, rules stay v6 |
| website build | `npx tsc --noEmit`, `npx next build` | both pass; 26 routes |
| logged-out access | every page of the built site | only `/`, `/login`, `/signup` open; every other page (admin, companies, exports) → `/login` |
| database without login | all 60 tables / views with the public key | nothing readable |
| website queries | every `.from().select()` / `.rpc()` with a literal list (67 + 35) | every table, column and function exists |
| login backend | Supabase auth | email login works; a wrong password gets `invalid_credentials` |
| secrets | tracked web files, built browser files, env files | no secret in `web/`; `.env`, `engine/.env`, `web/.env.local` are git-ignored; the app refuses a secret key |
| live site | businessenrich.vercel.app | `/` and `/login` answer 200, `/admin/emails` → login |
| mailbox check honesty | live: `--check`, heartbeat test | IP self test gives `blocked` with Hostinger's own words; saved; the admin page shows it |

## 3. The mailbox check from this PC (the IP problem)

- Your home IP is on the **Spamhaus PBL**: the DNS lookup
  `<home IP reversed>.zen.spamhaus.org` answered **127.0.0.11** = "PBL, Spamhaus maintained" (asked 26 Dec 2026 through
  your own network's resolver; Spamhaus's test address answered normally, so the answer is real). The PBL is a list
  of home / dynamic IP ranges that should not send mail directly. It is **not** SBL or XBL: nothing says spam or
  malware came from your line. Check it yourself any time at https://check.spamhaus.org/ (type the IP).
- Hostinger answers every mailbox question from this IP with `550 5.7.1 Service unavailable; client [IP] blocked
  using Spamhaus`, for a real and a made-up address alike. That says nothing about the mailbox.
- Port 25 from this PC is unstable: on 25 and 26 Dec the Gmail and Hostinger greetings each timed out at some times and
  arrived at others. On 26 Dec at 07:00 UTC Google's port 25 timed out 3 times out of 3 while ports 587 / 465 of the same
  servers connected in 0.1 s: this network (the gateway looks like a phone hotspot) blocks outgoing port 25. Proton
  VPN resets every port-25 connection. Your test that day: both Gmail addresses got no_connect (no answer),
  your own domain mailbox got not_probed: none could be tested from this PC.

**What the checker does now** (engine/email_smtp.py, email_validate.py):
1. From this machine it asks **only Google** mail servers (`EMAIL_SMTP_PROVIDERS`, default `Google`). Google
   answered the mailbox question itself from this IP on 25 Dec (gmail.com: 250 for a real address, 550 5.1.1 for a
   wrong one). Every other domain: **unknown, "not probed from this IP"**. No connection, never invalid.
2. A server that refuses us gets the answer **blocked**: unknown, never invalid, with the reason "the mail server
   refused our checker's IP". The rest of that batch is not asked.
3. **Circuit breaker** per mail server: blocked → not asked for 24 h; "try later" (4xx) → 30 min; no answer twice
   in a row → 30 min, doubling, at most 6 h. Saved in `email_smtp_hosts`.
4. **IP self test** at the checker's start and every 6 h: one `RCPT TO` your own sender address at your own mail
   server (no mail sent). Admin › Email verifier shows the result at the top: **"Our checker's IP is blocked by mail
   servers. This is about OUR IP, not about any mailbox."** plus the server's words and the paused servers.
5. Identity in `engine/.env`: `EMAIL_CHECK_HELO` (your domain), `EMAIL_CHECK_FROM` (a real mailbox on it)
   (only these two lines were changed). Bulk mailbox checks stay off (`EMAIL_SMTP_BULK` not set).

## 4. Email decisions (final)

- **Verified** only when the mail server accepted the mailbox (250). Accept-all servers = risky.
- **Invalid** only on a clear answer: not an email, a typo in the domain, throw-away / template / known third-party
  address, the domain does not exist or takes no mail, the server said "no such mailbox" (5.1.1 …), or a hard bounce.
- **No answer, a block, a timeout or "not probed" is never invalid**: unknown, asked again later.
- **No guessed emails.** Only addresses written on a page or in a listing; a typo fix is only a suggestion.
- Old statuses (likely good / deliverable / valid, from rules v1–v5) say **"mailbox untested"** everywhere (all
  three now; before, "deliverable" did not). They remain only in 26 old verify-list rows and 4 old, no-longer-current
  email rows.
- **Near-miss domain** (one letter from the company's own domain or a big provider): spelling 0 points, a fix
  suggested, never invalid; −25 business match near its own domain.
- **Bounces / unsubscribes** (`email_events`, add-only): hard_bounce = invalid + do not contact; unsubscribed /
  complaint / do_not_contact = do not contact; soft_bounce and sent change nothing. Added with
  `engine/email_event.py` (dry run first); no website form, on purpose.
- Stopped verify checks: an email the check never reached now shows "Not checked", not a spinning "Checking…"
  (jobs 17–19 had that).

## 5. What changed in this round (not committed)

| file | change |
|---|---|
| engine/email_smtp.py | `blocked` answer, `is_block`, circuit breaker, IP self test |
| engine/email_validate.py | Google-only policy, `not_probed`, breaker load / save, self test in the checker and `--check`, IP status on the heartbeat |
| engine/email_rules.py | `smtp_ip_blocked`, `smtp_not_probed` → unknown (never invalid); words, steps |
| engine/email_rules_test.py | tests for all of it (fake block / silent / busy servers) |
| engine/sql/email_check_10.sql | **applied 26 Dec**: `email_smtp_hosts`, 4 heartbeat columns (only adds) |
| engine/.env.example, engine/deploy/README.md | the new settings; how to run the mailbox check on a server |
| web: emails page, ui, steps, StepsTab, VerifyTab, emailCheck, emailSteps, companies columns + page, job export | IP status panel, the new reasons, "mailbox untested" for all old statuses, "Not checked" for stopped items |
| README.md | rewritten (the old one described a `D:\scrping` folder) |
| requirements.txt | `psycopg[binary]` added (every engine database script needs it; a fresh setup would fail without it) |
| docs/EMAIL_VALIDATION_LOGIC.md, docs/email_check.md | match the code |
| docs/EMAIL_PROVIDER_ADAPTER.md | **removed** (a design for paid verifier APIs; you build your own) |

Already clean before this round: the two empty `email_api_*` tables were dropped on 25 Dec (email_check_8.sql).
Backups of every touched file: `engine/state/backup/final_20261226/` (git-ignored).

## 6. What you must do by hand

1. **Restart the worker** (`engine\start_worker.bat`, one window only): the new checker code runs only after that. The
   worker and the email checker were offline (last seen 25 Dec, 13:37 UTC).
2. **Commit and push** when you are happy (Vercel deploys `main`). The SQL is already applied and only adds, so the
   live site keeps working before and after the push. `docs/AUDIT_2026-12.md` stays uncommitted, as you asked.
3. **Decide about open signup** (the biggest risk, section 7): Supabase dashboard → Authentication → Sign In /
   Providers → switch off "Allow new users to sign up". Or later apply `security_1.sql` together with the web changes on the
   `security-members-gate` branch (both untouched).
4. **For real mailbox checks of all domains** (only if you want them): a small server with outgoing port 25 open and a
   settable reverse DNS (ask the provider before buying; Oracle Free blocks port 25 by default), an A record
   `mail.yourdomain → server IP` and PTR `server IP → mail.yourdomain`, then follow engine/deploy/README.md
   ("Mailbox check on the server"). No email account, webmail or paid API is needed. Removing a home IP from the PBL
   is not the fix: the PBL is meant for home lines.
5. No other SQL is waiting. Keys: nothing new. DNS: nothing needed unless you do step 4.

## 7. Risks

1. **Anyone can sign up, and every confirmed account can read all business data** (businesses, people, emails,
   sources: RLS `using (true)` for logged-in users). Not exploitable without an account, but signup is open with email
   confirmation. Fix: step 6.3.
2. The home line's port 25 is unstable and Google could start refusing this IP too. Then the checker shows "blocked"
   and pauses Google; no email becomes invalid.
3. A PC checker and a server checker at the same time take turns on jobs; the PC one would answer "not probed" for
   every non-Google domain. Switch the mailbox check off on the PC when a server runs it.
4. Size: 231 MB of 400 MB; a big new region (e.g. all of NSW) could pass the limit. Writes stop at 390 MB by design.
5. 182 possible duplicates are not decided (Admin › Review).

## 8. Not verified (be careful)

- **Admin pages while logged in** (locations, jobs, collect, email verify) were not opened in a browser: no login was
  used. Checked instead: types and build, logged-out redirects, every query's tables / columns / functions, the new
  queries' syntax, and the data behind them.
- **A live Google mailbox answer after this change.** It was not tested on anyone's address (your rule); the code path
  is covered by tests with fake servers, and Google's answers from this IP were seen on 25 Dec. Google Workspace
  domains (MX `aspmx.l.google.com`) were never tested live.
- **Which commit Vercel runs**: no Vercel / GitHub CLI access here. The site answers; the version is unknown.
- **Collect jobs** (Google / Overture) were not run: no scraping without your OK.
- Hostinger's second mail server (`mx2`) was not asked in this round.
- Lint: other engine scripts have unused imports / variables (cosmetic, untouched); no undefined names anywhere.
