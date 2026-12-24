# Mailbox check through a verification service: design (not built)

Status: **design only**, 24 December 2026. No code, no table, no account and no paid call exist for this. Nothing here
runs until it is built and switched on.

## 1. Why

Stage 7 (does this exact mailbox exist?) is off: outgoing port 25 is closed on this network, so the email checker
cannot ask a mail server itself. A verification service (NeverBounce, ZeroBounce, Hunter…) can ask for us. The rules
already know what to do with a mailbox answer: they read `email_checks.smtp_result`, which `--level smtp` fills today.
An adapter would fill the same field from a service's answer, and keep the service's own words next to it.

## 2. The four mailbox results the rules understand (today)

`email_checks.smtp_result` (engine/sql/email_check_1.sql) and what `score()` in engine/email_rules.py does with it:

| Mapped result | Meaning | Effect today |
|---|---|---|
| `accepted` | the mailbox exists | +15; lifts the free-mail cap (69) and the typed cap (69); step 7 ✓; reason `mailbox_ok`; CSV `mailbox_tested = true`; the website stops saying "mailbox untested" |
| `rejected` | the mailbox does not exist | hard fail: **invalid, score 2**, reason `mailbox_not_found` |
| `catch_all` | the server says yes to every address, so "yes" proves nothing | −5 (company email) / −10 (on its own); step 7 warning; reason `accept_all` |
| `unknown` | no clear answer | no points; step 7 "lookup failed"; reason `smtp_unknown` |
| `''` | not asked | step 7 "not tested" |

**Proposed fifth result: `do_not_mail`.** Some services also say "the mailbox may exist, but never send to it"
(spam trap, known complainer, throw-away, toxic). Proposal: treat it like an unsubscribe: status **suppressed**,
score 0, new reason `provider_do_not_mail` ("a verification service says never email it"). This needs a rules change
and your OK; it is not in rules v3.

## 3. Vendor words → our result

Read from each vendor's official documentation on 24 December 2026. The raw words are always stored as they came
(section 4), so a mapping can be changed later without asking the service again.

### NeverBounce (single check, field `result`)

Source: https://developers.neverbounce.com/reference/single-check (page updated 16 June 2025). Their separate
"result codes" page answered 404 on that day; the words below are from the single-check reference.

| `result` | Their meaning | Our result |
|---|---|---|
| `valid` | "Verified as real address" | `accepted` |
| `invalid` | "Verified as not valid" | `rejected` |
| `catchall` | "Accept-all (Unverifiable)" | `catch_all` |
| `unknown` | "The server cannot be reached" | `unknown` |
| `disposable` | throw-away address | `do_not_mail` (proposed) |

Also returned and worth keeping: `flags` (e.g. `has_dns_mx`, `free_email_host`, `role_account`, `accepts_all`,
`smtp_connectable`, `spelling_mistake`, `spamtrap_network`, `bad_dns`) and `suggested_correction` (goes to our
`suggestion`, never changes the email).

### ZeroBounce (API v2, fields `status` + `sub_status`)

Sources: https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-validate-emails/ and
https://www.zerobounce.net/docs/email-validation-api-quickstart/v2-status-codes/

| `status` | `sub_status` (examples from their list) | Our result |
|---|---|---|
| `valid` | `alias_address`, `leading_period_removed`, `alternate`, `gold`, `accept_all` (they vetted a catch-all server and call it valid), `role_based_accept_all`, `ai_agent_mailbox` | `accepted` |
| `invalid` | `mailbox_not_found`, `does_not_accept_mail`, `failed_syntax_check`, `possible_typo`, `no_dns_entries`, `unroutable_ip_address` | `rejected` |
| `invalid` | `mailbox_quota_exceeded` (mailbox full) | `rejected` (keep the sub_status: a full mailbox can come back) |
| `catch-all` | (`ai_agent_mailbox`) | `catch_all` |
| `unknown` | `antispam_system`, `exception_occurred`, `failed_smtp_connection`, `forcible_disconnect`, `greylisted`, `mail_server_did_not_respond`, `mail_server_temporary_error`, `timeout_exceeded` | `unknown` (ZeroBounce does not charge for these) |
| `spamtrap` | – | `do_not_mail` (proposed) |
| `abuse` | – | `do_not_mail` (proposed) |
| `do_not_mail` | `disposable`, `toxic`, `global_suppression`, `possible_trap` | `do_not_mail` (proposed) |
| `do_not_mail` | `role_based` | **`unknown`**, not do-not-mail: for local businesses info@ / reception@ is often the only address, and "role based" says nothing about the mailbox |
| `do_not_mail` | `role_based_catch_all` | `catch_all` |
| `do_not_mail` | `mx_forward` | `unknown` |

Also worth keeping: `did_you_mean` (→ `suggestion`), `free_email`, `mx_found`, `smtp_provider`, `processed_at`.

### Hunter (Email Verifier API v2, field `status`)

Source: https://hunter.io/api-documentation/v2#email-verifier

| `status` | Our result |
|---|---|
| `valid` | `accepted` |
| `invalid` | `rejected` |
| `accept_all` | `catch_all` |
| `unknown` | `unknown` |
| `disposable` | `do_not_mail` (proposed) |
| `webmail` | `accepted` only if `smtp_check` is true, else `unknown` (**to confirm on the first test call**: the documentation does not say clearly what `webmail` proves) |

HTTP answers that are not a result:

- **202**: still checking. Store nothing and ask again later.
- **222**: the mail server answered strangely. Store `unknown`.
- **451** `claimed_email`: the owner asked Hunter not to process it. Store `unknown` with the raw word `claimed_email` and never ask Hunter about it again.

The field `result` (deliverable / undeliverable / risky) is marked deprecated by Hunter: read `status` only.

### Kickbox

docs.kickbox.com refused automatic reading on 24 December 2026, so no mapping is written here. It is not guessed.
Read the page by hand before choosing Kickbox.

## 4. What to store (proposed SQL: **not created**)

One row per question asked, only ever added to (like `email_events`), so every answer and its cost stays visible:

```sql
create table public.email_mailbox_checks (
    id              bigint generated always as identity primary key,
    email           text not null check (email = lower(btrim(email))),   -- one question per address, not per business
    provider        text not null,              -- 'neverbounce' | 'zerobounce' | 'hunter' | 'smtp' (our own check)
    raw_status      text not null,              -- exactly as the service said it: 'catchall', 'catch-all', 'accept_all'...
    raw_sub_status  text not null default '',   -- ZeroBounce sub_status, NeverBounce flags joined, Hunter HTTP code
    mapped          text not null check (mapped in ('accepted', 'rejected', 'catch_all', 'unknown', 'do_not_mail')),
    suggestion      text not null default '',   -- their spelling fix, shown only
    checked_at      timestamptz not null,       -- when the service checked it (their processed_at / verification date)
    created_at      timestamptz not null default now()
);
create index on public.email_mailbox_checks (email, checked_at desc);
-- RLS on, admins read, only the engine (service key) adds rows; same add-only trigger as email_events
```

The email check would then use the **newest** row per address: `mapped` goes into `email_checks.smtp_result`, and
`checked_at` into `smtp_checked_at`. One new column, `email_checks.smtp_provider text default ''`, would say who
answered, so the website can show "mailbox confirmed by ZeroBounce, 3 Jan".

## 5. Rules for asking (so it never costs a surprise)

1. **Only when an admin asks**, per list or per filter, with the number of addresses and the price shown first.
   Never by the daily refresh, never by the worker on its own.
2. **One question per address**: 16,686 emails are 15,046 different addresses today. An answer counts for every business
   with that address.
3. **Skip** invalid and suppressed addresses (an answer cannot help them). Ask likely good and deliverable ones first.
4. **Keep answers**: accepted / rejected / catch-all for 90 days; unknown is asked again after 7 days at most once a
   week; do_not_mail is never asked again.
5. **The API key lives only in engine/.env** (for example `EMAIL_VERIFY_PROVIDER=zerobounce` and
   `EMAIL_VERIFY_KEY=...`). The website never sees it, and the website never calls the service.
6. **Privacy:** sending addresses to a service shares them with that company. Read its data terms before the first call.

## 6. The adapter itself (sketch)

One small file per vendor, all with the same shape, in engine/ (not written yet):

```python
def verify(addresses: list[str]) -> list[dict]:
    """[{email, provider, raw_status, raw_sub_status, mapped, suggestion, checked_at}] (one per address, any order)"""
```

The email checker calls `verify` only for the addresses chosen in section 5, saves the rows (section 4), then scores as
usual. Nothing else in the rules changes, apart from the proposed `do_not_mail` result.

## 7. Open questions for you

- Which vendor (price per check, data terms, AU/NZ coverage)?
- Is the `do_not_mail` → suppressed proposal right, or should it be invalid?
- 90 days before asking again: shorter or longer?
