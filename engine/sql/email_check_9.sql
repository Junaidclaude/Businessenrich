-- email_check_9.sql: rules v6. The score now says how sure we are that the MAILBOX exists (points per test: format 5,
-- spelling 5, blocklist 5, domain 5, mail server 10, mail server answered 10, mailbox accepted 50, not accept-all 10).
-- How well an email fits the business it was found on is a separate number (match_score / business_match).
--
-- 1. New statuses: verified (the mail server accepted the mailbox) and unverified (format, domain and mail server are
--    fine, the mailbox was not tested). The old statuses stay allowed, so old verify-job results stay valid.
-- 2. New columns: match_score (0-100) and business_match (high | medium | low | '' = not compared with a company) on
--    email_checks, email_best and email_verify_items; email_best.verified_count; email_verify_items.smtp_result.
-- 3. The views email_check_progress and email_check_provider_counts get new columns at the END. The old columns stay,
--    so the live website keeps working until its new version is deployed.
-- Nothing is deleted.
--
-- Run:  .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_9.sql            dry run
--       .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_9.sql --apply

-- 2. columns -------------------------------------------------------------------------------------------------------------
alter table public.email_checks add column if not exists match_score smallint not null default 0;
alter table public.email_checks add column if not exists business_match text not null default '';
alter table public.email_best add column if not exists match_score smallint not null default 0;
alter table public.email_best add column if not exists business_match text not null default '';
alter table public.email_best add column if not exists verified_count smallint not null default 0;
alter table public.email_verify_items add column if not exists match_score smallint not null default 0;
alter table public.email_verify_items add column if not exists business_match text not null default '';
alter table public.email_verify_items add column if not exists smtp_result text not null default '';

alter table public.email_checks drop constraint if exists email_checks_business_match_check;
alter table public.email_checks add constraint email_checks_business_match_check
    check (business_match in ('', 'high', 'medium', 'low'));
alter table public.email_best drop constraint if exists email_best_business_match_check;
alter table public.email_best add constraint email_best_business_match_check
    check (business_match in ('', 'high', 'medium', 'low'));
alter table public.email_verify_items drop constraint if exists email_verify_items_business_match_check;
alter table public.email_verify_items add constraint email_verify_items_business_match_check
    check (business_match in ('', 'high', 'medium', 'low'));

-- 1. statuses ------------------------------------------------------------------------------------------------------------
alter table public.email_checks drop constraint if exists email_checks_status_check;
alter table public.email_checks add constraint email_checks_status_check check (status in
    ('verified', 'unverified', 'risky', 'unknown', 'invalid', 'suppressed', 'likely_good', 'deliverable_unverified', 'valid'));
alter table public.email_best drop constraint if exists email_best_status_check;
alter table public.email_best add constraint email_best_status_check check (status in
    ('verified', 'unverified', 'risky', 'unknown', 'invalid', 'suppressed', 'none', 'likely_good', 'deliverable_unverified',
     'valid'));
alter table public.email_verify_items drop constraint if exists email_verify_items_status_check;
alter table public.email_verify_items add constraint email_verify_items_status_check check (status in
    ('pending', 'verified', 'unverified', 'risky', 'unknown', 'invalid', 'suppressed', 'likely_good', 'deliverable_unverified',
     'valid'));

-- 3. views (old columns unchanged and in the same order; the rules-v6 columns at the end) --------------------------------
create or replace view public.email_check_progress with (security_invoker = true) as
with pairs as (
    select distinct b.id as business_id, lower(btrim(e.v)) as raw_key
    from public.businesses b
    cross join lateral unnest(array_prepend(b.email, coalesce(b.emails, '{}'::text[]))) e(v)
    where b.merged_into_id is null and e.v is not null and btrim(e.v) <> ''
), ver as (
    select greatest(coalesce((select max(algo_version) from public.email_checks)::integer, 0),
                    coalesce((select max(algo_version) from public.email_check_runs where status = 'done')::integer, 0)) as v
), j as (
    select p.business_id, c.status, c.algo_version, c.business_match
    from pairs p
    left join public.email_checks c on c.business_id = p.business_id and c.raw_key = p.raw_key
), fin as (
    select array['verified', 'unverified', 'risky', 'invalid', 'suppressed',
                 'likely_good', 'deliverable_unverified', 'valid']::text[] as s
), best as (
    select eb.status, eb.business_match
    from public.email_best eb
    join public.businesses b on b.id = eb.business_id
    where b.merged_into_id is null
)
select count(*)::integer as pairs_total,
    count(*) filter (where j.status = any (fin.s) and j.algo_version >= ver.v)::integer as pairs_done,
    count(*) filter (where j.status is null)::integer as never_checked,
    count(*) filter (where j.status = 'unknown')::integer as needs_retry,
    count(*) filter (where j.status = any (fin.s) and j.algo_version < ver.v)::integer as old_version,
    count(*) filter (where j.status = 'valid')::integer as valid,
    count(*) filter (where j.status = 'risky')::integer as risky,
    count(*) filter (where j.status = 'invalid')::integer as invalid,
    count(distinct j.business_id)::integer as businesses_with_email,
    (select count(*) from best where status = 'valid')::integer as businesses_valid,
    (select count(*) from best where status = 'risky')::integer as businesses_risky,
    (select count(*) from best where status = 'invalid')::integer as businesses_invalid,
    (select count(*) from public.email_domains where dns_checked_at is not null)::integer as domains_checked,
    (select count(*) from public.email_domains where dns_status in ('error', 'servfail'))::integer as domains_failed,
    (select max(checked_at) from public.email_checks) as last_checked_at,
    max(ver.v) as algo_version,
    count(*) filter (where j.status = 'likely_good')::integer as likely_good,
    count(*) filter (where j.status = 'deliverable_unverified')::integer as deliverable,
    count(*) filter (where j.status = 'unknown')::integer as unknown,
    (select count(*) from best where status = 'likely_good')::integer as businesses_likely_good,
    (select count(*) from best where status = 'deliverable_unverified')::integer as businesses_deliverable,
    (select count(*) from best where status = 'unknown')::integer as businesses_unknown,
    count(*) filter (where j.status = 'suppressed')::integer as suppressed,
    -- rules v6
    count(*) filter (where j.status = 'verified')::integer as verified,
    count(*) filter (where j.status = 'unverified')::integer as unverified,
    (select count(*) from best where status = 'verified')::integer as businesses_verified,
    (select count(*) from best where status = 'unverified')::integer as businesses_unverified,
    (select count(*) from best where status = 'suppressed')::integer as businesses_suppressed,
    count(*) filter (where j.business_match = 'high' and j.status not in ('invalid', 'suppressed'))::integer as match_high,
    count(*) filter (where j.business_match = 'medium' and j.status not in ('invalid', 'suppressed'))::integer as match_medium,
    count(*) filter (where j.business_match = 'low' and j.status not in ('invalid', 'suppressed'))::integer as match_low,
    (select count(*) from best where business_match = 'high'
                                 and status not in ('invalid', 'suppressed', 'none'))::integer as businesses_match_high,
    (select count(*) from best where business_match = 'medium'
                                 and status not in ('invalid', 'suppressed', 'none'))::integer as businesses_match_medium,
    (select count(*) from best where business_match = 'low'
                                 and status not in ('invalid', 'suppressed', 'none'))::integer as businesses_match_low
from j cross join ver cross join fin;

create or replace view public.email_check_provider_counts with (security_invoker = true) as
select coalesce(nullif(mx_provider, ''), '(none)') as provider,
    count(*)::integer as emails,
    count(*) filter (where status = 'valid')::integer as valid,
    count(*) filter (where status = 'likely_good')::integer as likely_good,
    count(*) filter (where status = 'deliverable_unverified')::integer as deliverable,
    count(*) filter (where status = 'verified')::integer as verified,
    count(*) filter (where status = 'unverified')::integer as unverified
from public.email_checks c
where is_current
group by coalesce(nullif(mx_provider, ''), '(none)');
