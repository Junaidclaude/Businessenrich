-- email_check_3_2.sql: email check, rules v2 (replaces email_check_3.sql, which was never run: its evidence
-- table could grow past 15 MB)
--
-- 1. the new statuses: likely_good / deliverable_unverified / risky / unknown / invalid
--    The 3 status checks are REPLACED (drop + add, same name). The old value 'valid' stays allowed until the full
--    re-check has given every email its new status; nothing is deleted or changed in the rows themselves.
-- 2. new table email_evidence: where the crawler found each email, one row per business + email (best page URL,
--    mailto / text / JSON-LD, page type, every way / kind of page, footer, "site by / designed by" credit).
--    Filled by google_area.py on its next website visits.
-- 3. 2 views: same columns as before (old ones stay, they read 0 after the re-check) + new columns at the end;
--    a DNS "server failure" now counts as "no answer" like a timeout.
--
-- Run by: python engine/run_sql.py engine/sql/email_check_3_2.sql   (after the user's OK)

begin;

-- 1. statuses -----------------------------------------------------------------------------------------------------
alter table public.email_checks drop constraint email_checks_status_check;
alter table public.email_checks add constraint email_checks_status_check
    check (status in ('likely_good', 'deliverable_unverified', 'risky', 'unknown', 'invalid', 'valid'));

alter table public.email_best drop constraint email_best_status_check;
alter table public.email_best add constraint email_best_status_check
    check (status in ('likely_good', 'deliverable_unverified', 'risky', 'unknown', 'invalid', 'none', 'valid'));

alter table public.email_verify_items drop constraint email_verify_items_status_check;
alter table public.email_verify_items add constraint email_verify_items_status_check
    check (status in ('pending', 'likely_good', 'deliverable_unverified', 'risky', 'unknown', 'invalid', 'valid'));

-- 2. evidence: ONE row per business + email (the full per-page list would be 26-156 MB; this is about 6 MB) ---------
create table if not exists public.email_evidence (
    business_id  bigint not null references public.businesses (id) on delete cascade,
    email        text not null,
    page_url     text not null,                           -- the best page it was found on (designer credit, else contact page)
    method       text not null check (method in ('mailto', 'text', 'jsonld')),             -- how, on that page
    page_type    text not null default 'other' check (page_type in ('contact', 'about', 'footer', 'other')),
    methods      text[] not null default '{}' check (methods <@ array['mailto', 'text', 'jsonld']),             -- every way
    page_types   text[] not null default '{}' check (page_types <@ array['contact', 'about', 'footer', 'other']), -- every kind of page
    pages        smallint not null default 1,             -- on how many pages of the site
    in_footer    boolean not null default false,          -- only ever in the page footer
    credit       boolean not null default false,          -- next to "site by / designed by / powered by ..."
    context      text not null default '',                -- up to 120 characters around it
    source       text not null default 'website_crawl',
    found_at     timestamptz not null default now(),      -- first time seen on the site
    checked_at   timestamptz not null default now(),      -- last time seen on the site
    primary key (business_id, email)
);

alter table public.email_evidence enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_evidence' and policyname = 'email_evidence_read') then
        create policy email_evidence_read on public.email_evidence for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_evidence from anon;
grant select on public.email_evidence to authenticated;

-- 3. views (create or replace: same columns in the same order, new ones at the end) ----------------------------
create or replace view public.email_check_progress with (security_invoker = true) as
with pairs as (
    select distinct b.id as business_id, lower(btrim(e.v)) as raw_key
    from public.businesses b
    cross join lateral unnest(array_prepend(b.email, coalesce(b.emails, '{}'::text[]))) as e(v)
    where b.merged_into_id is null and e.v is not null and btrim(e.v) <> ''
),
ver as (
    select greatest(coalesce((select max(algo_version) from public.email_checks), 0),
                    coalesce((select max(algo_version) from public.email_check_runs where status = 'done'), 0)) as v
),
j as (
    select p.business_id, c.status, c.algo_version
    from pairs p
    left join public.email_checks c on c.business_id = p.business_id and c.raw_key = p.raw_key
),
fin as (select array['likely_good', 'deliverable_unverified', 'risky', 'invalid', 'valid'] as s)
select
    count(*)::int                                                                                       as pairs_total,
    (count(*) filter (where j.status = any (fin.s) and j.algo_version >= ver.v))::int                   as pairs_done,
    (count(*) filter (where j.status is null))::int                                                     as never_checked,
    (count(*) filter (where j.status = 'unknown'))::int                                                 as needs_retry,
    (count(*) filter (where j.status = any (fin.s) and j.algo_version < ver.v))::int                    as old_version,
    (count(*) filter (where j.status = 'valid'))::int                                                   as valid,
    (count(*) filter (where j.status = 'risky'))::int                                                   as risky,
    (count(*) filter (where j.status = 'invalid'))::int                                                 as invalid,
    (count(distinct j.business_id))::int                                                                as businesses_with_email,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'valid')::int                                     as businesses_valid,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'risky')::int                                     as businesses_risky,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'invalid')::int                                   as businesses_invalid,
    (select count(*) from public.email_domains where dns_checked_at is not null)::int                   as domains_checked,
    (select count(*) from public.email_domains where dns_status in ('error', 'servfail'))::int          as domains_failed,
    (select max(checked_at) from public.email_checks)                                                   as last_checked_at,
    max(ver.v)::int                                                                                     as algo_version,
    -- new (rules v2)
    (count(*) filter (where j.status = 'likely_good'))::int                                             as likely_good,
    (count(*) filter (where j.status = 'deliverable_unverified'))::int                                  as deliverable,
    (count(*) filter (where j.status = 'unknown'))::int                                                 as unknown,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'likely_good')::int                               as businesses_likely_good,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'deliverable_unverified')::int                    as businesses_deliverable,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'unknown')::int                                   as businesses_unknown
from j cross join ver cross join fin;

create or replace view public.email_check_provider_counts with (security_invoker = true) as
select coalesce(nullif(c.mx_provider, ''), '(none)') as provider, count(*)::int as emails,
       (count(*) filter (where c.status = 'valid'))::int as valid,
       (count(*) filter (where c.status = 'likely_good'))::int as likely_good,
       (count(*) filter (where c.status = 'deliverable_unverified'))::int as deliverable
from public.email_checks c
where c.is_current
group by 1;

revoke all on public.email_check_progress, public.email_check_provider_counts from anon;
grant select on public.email_check_progress, public.email_check_provider_counts to authenticated;

commit;
