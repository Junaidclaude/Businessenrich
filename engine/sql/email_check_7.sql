-- email_check_7.sql: email check rules v4 (do-not-contact flag, one main reason per row, QuickEmailVerification cache)
--
-- 1. email_checks + email_best get 2 columns:
--      reason          the main reason of the status (no_mx, typo_domain, disposable, parked_domain, no_reply ...)
--      do_not_contact  true = never send to this address (no-reply, unsubscribed, complaint, do-not-contact list,
--                      hard bounce). Exports leave these addresses out.
-- 2. email_events: new event 'do_not_contact' (an address you never want to email). The table stays add-only.
-- 3. email_checks.level may be 'api' (the mailbox was checked by QuickEmailVerification).
-- 4. New table email_api_checks: the QUEUE + CACHE of the mailbox check API (one row per address).
--      state queued -> done (result valid / invalid / unknown) or error (after 3 failed tries)
-- 5. New table email_api_usage: calls per day (the free plan allows 100 a day).
--
-- Additions only: no table, column or row is removed; the 2 checks are replaced with wider ones (every value allowed
-- before is still allowed).
-- Run by: python engine/run_sql.py engine/sql/email_check_7.sql --apply   (after the user's OK)

begin;

-- 1. reason + do_not_contact -----------------------------------------------------------------------------------------
alter table public.email_checks add column if not exists reason text not null default '';
alter table public.email_checks add column if not exists do_not_contact boolean not null default false;
alter table public.email_best add column if not exists reason text not null default '';
alter table public.email_best add column if not exists do_not_contact boolean not null default false;
create index if not exists email_checks_dnc_idx on public.email_checks (email) where do_not_contact;

comment on column public.email_checks.reason is 'main reason of the status (email_rules.main_reason)';
comment on column public.email_checks.do_not_contact is
    'never send: no-reply, unsubscribed, complaint, do-not-contact list or hard bounce';

-- 2. event do_not_contact ----------------------------------------------------------------------------------------------
alter table public.email_events drop constraint email_events_event_check;
alter table public.email_events add constraint email_events_event_check
    check (event in ('sent', 'hard_bounce', 'soft_bounce', 'complaint', 'unsubscribed', 'do_not_contact'));

-- 3. level 'api' ---------------------------------------------------------------------------------------------------------
alter table public.email_checks drop constraint email_checks_level_check;
alter table public.email_checks add constraint email_checks_level_check
    check (level in ('offline', 'dns', 'smtp', 'api'));

-- 4. API queue + cache -------------------------------------------------------------------------------------------------
create table if not exists public.email_api_checks (
    email         text primary key check (email = lower(btrim(email)) and position('@' in email) > 1),
    provider      text not null default 'quickemailverification',
    state         text not null default 'queued' check (state in ('queued', 'done', 'error')),
    priority      smallint not null default 0,            -- higher first (score, +20 for the main email)
    result        text not null default '' check (result in ('', 'valid', 'invalid', 'unknown')),
    reason        text not null default '',               -- the API's reason (accepted_email, rejected_email ...)
    accept_all    boolean,                                -- true = catch-all domain
    disposable    boolean,
    role          boolean,
    free          boolean,
    safe_to_send  boolean,
    did_you_mean  text not null default '',
    tries         smallint not null default 0,
    note          text not null default '',               -- last error text (never the key)
    queued_at     timestamptz not null default now(),
    checked_at    timestamptz
);
create index if not exists email_api_checks_queue_idx on public.email_api_checks (priority desc, queued_at)
    where state = 'queued';

comment on table public.email_api_checks is
    'mailbox check API (QuickEmailVerification): queue + cache, one row per address (engine/email_qev.py)';

-- 5. calls per day -------------------------------------------------------------------------------------------------------
create table if not exists public.email_api_usage (
    day           date not null,                          -- UTC day
    provider      text not null default 'quickemailverification',
    calls         integer not null default 0,             -- every call made (also unknown answers)
    charged       integer not null default 0,             -- valid / invalid answers (unknown is free)
    credits_left  integer,                                -- from the X-QEV-Remaining-Credits header
    last_error    text not null default '',
    updated_at    timestamptz not null default now(),
    primary key (day, provider)
);

-- read by admins on the website; only the engine (database connection) writes
alter table public.email_api_checks enable row level security;
alter table public.email_api_usage enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_api_checks' and policyname = 'email_api_checks_read') then
        create policy email_api_checks_read on public.email_api_checks for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_api_usage' and policyname = 'email_api_usage_read') then
        create policy email_api_usage_read on public.email_api_usage for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_api_checks from anon, authenticated;
revoke all on public.email_api_usage from anon, authenticated;
grant select on public.email_api_checks to authenticated;
grant select on public.email_api_usage to authenticated;

commit;

notify pgrst, 'reload schema';
