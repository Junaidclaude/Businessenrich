-- email_check_5.sql: email events + the status "suppressed" (email check rules v3)
--
-- 1. New table email_events: one row per event, ONLY ever added to. A trigger refuses changes and removals; the
--    one exception is the database itself emptying business_id when that business is removed (the event stays).
--    event: sent | hard_bounce | soft_bounce | complaint | unsubscribed.
--    Nothing here sends email. Rows will come from whatever sends mail later (an import, or by hand).
--    An event counts for the ADDRESS on every business (lower case, trimmed), not just the one listing.
-- 2. Rules (engine/email_rules.py, score):
--      hard_bounce              -> status invalid, score 2 (reason hard_bounce)
--      unsubscribed / complaint -> status suppressed, score 0: never used again (reason unsubscribed / complaint)
--      sent / soft_bounce       -> kept, change nothing
-- 3. The status 'suppressed' is allowed in email_checks, email_best and email_verify_items: the 3 status checks are
--    REPLACED (drop + add, same name, every value allowed before is still allowed). No row is changed.
-- 4. email_check_progress: 'suppressed' counts as checked; new column "suppressed" at the end (same columns before).
--
-- Additions only otherwise: no table, column or row is removed.
-- Run by: python engine/run_sql.py engine/sql/email_check_5.sql --apply   (after the user's OK)

begin;

-- 1. events ---------------------------------------------------------------------------------------------------------
create table if not exists public.email_events (
    id           bigint generated always as identity primary key,
    business_id  bigint references public.businesses (id) on delete set null,   -- the listing it was sent for (may be empty)
    email        text not null check (email = lower(btrim(email)) and position('@' in email) > 1),
    event        text not null check (event in ('sent', 'hard_bounce', 'soft_bounce', 'complaint', 'unsubscribed')),
    event_at     timestamptz not null,                                           -- when it happened
    note         text not null default '',                                       -- e.g. the bounce message, the list name
    created_at   timestamptz not null default now()                              -- when it was added here
);
create index if not exists email_events_email_idx on public.email_events (email);
create index if not exists email_events_business_idx on public.email_events (business_id) where business_id is not null;

comment on table public.email_events is
    'add-only log of what happened to an address: hard_bounce -> invalid; complaint / unsubscribed -> suppressed (never used again)';

create or replace function public.email_events_add_only() returns trigger
language plpgsql set search_path = '' as $$
begin
    if tg_op = 'UPDATE' then
        if old.business_id is not null and new.business_id is null
           and (new.id, new.email, new.event, new.event_at, new.note, new.created_at)
               is not distinct from (old.id, old.email, old.event, old.event_at, old.note, old.created_at) then
            return new;      -- the business was removed (on delete set null): the event itself stays as it was
        end if;
    end if;
    raise exception 'email_events is add-only: % is not allowed (add a new event instead)', tg_op;
end $$;

create or replace trigger email_events_add_only before update or delete on public.email_events
    for each row execute function public.email_events_add_only();
create or replace trigger email_events_no_empty before truncate on public.email_events
    for each statement execute function public.email_events_add_only();

alter table public.email_events enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_events' and policyname = 'email_events_read') then
        create policy email_events_read on public.email_events for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_events from anon;
revoke all on public.email_events from authenticated;
grant select on public.email_events to authenticated;          -- admins read it; only the engine (service key) adds rows

-- 2. the status 'suppressed' ---------------------------------------------------------------------------------------
alter table public.email_checks drop constraint email_checks_status_check;
alter table public.email_checks add constraint email_checks_status_check
    check (status in ('likely_good', 'deliverable_unverified', 'risky', 'unknown', 'invalid', 'suppressed', 'valid'));

alter table public.email_best drop constraint email_best_status_check;
alter table public.email_best add constraint email_best_status_check
    check (status in ('likely_good', 'deliverable_unverified', 'risky', 'unknown', 'invalid', 'suppressed', 'none', 'valid'));

alter table public.email_verify_items drop constraint email_verify_items_status_check;
alter table public.email_verify_items add constraint email_verify_items_status_check
    check (status in ('pending', 'likely_good', 'deliverable_unverified', 'risky', 'unknown', 'invalid', 'suppressed', 'valid'));

-- 3. progress view: the same columns in the same order (email_check_3_2.sql), 'suppressed' counts as checked, ----------
--    one new column at the end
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
fin as (select array['likely_good', 'deliverable_unverified', 'risky', 'invalid', 'suppressed', 'valid'] as s)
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
    (count(*) filter (where j.status = 'likely_good'))::int                                             as likely_good,
    (count(*) filter (where j.status = 'deliverable_unverified'))::int                                  as deliverable,
    (count(*) filter (where j.status = 'unknown'))::int                                                 as unknown,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'likely_good')::int                               as businesses_likely_good,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'deliverable_unverified')::int                    as businesses_deliverable,
    (select count(*) from public.email_best eb join public.businesses b on b.id = eb.business_id
      where b.merged_into_id is null and eb.status = 'unknown')::int                                   as businesses_unknown,
    -- new (rules v3)
    (count(*) filter (where j.status = 'suppressed'))::int                                              as suppressed
from j cross join ver cross join fin;

revoke all on public.email_check_progress from anon;
grant select on public.email_check_progress to authenticated;

commit;
