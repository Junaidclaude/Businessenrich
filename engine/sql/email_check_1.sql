-- email_check_1.sql : EMAIL CHECK (additions only: 4 new tables, 3 views, 2 admin functions)
-- Run:  python engine/run_sql.py engine/sql/email_check_1.sql --apply
-- Nothing that exists is changed: businesses gets NO new column (results live in their own tables, so the
-- "Updated" date of a company does not move when its email is checked).
--
--   email_domains      one row per email domain: DNS answer (mail servers) + optional mailbox-check answer
--   email_checks       one row per business + email: status, score 0-100, reasons, evidence, previous result
--   email_best         one row per business: its best email + status (Companies page badge / filter)
--   email_check_runs   every check run with live progress (Admin > Email check shows it, Stop button)
--   views: email_check_progress (done / remaining in one row), email_check_reason_counts, email_check_provider_counts
--   functions: email_check_request(mode, level), email_check_stop(id)  (admins only, used by the website buttons)
-- Written by engine/email_validate.py (direct database connection from engine/.env). The website only reads,
-- except the two admin functions, which only add / stop a run row.
begin;

-- 1 email_domains ---------------------------------------------------------------------------------------------------
create table if not exists public.email_domains (
    domain          text primary key,
    dns_status      text not null default ''
                    check (dns_status in ('', 'ok', 'no_mx', 'null_mx', 'nxdomain', 'no_mail', 'parked', 'servfail', 'error')),
    mx_hosts        text[] not null default '{}',
    mx_provider     text not null default '',
    has_a           boolean,
    dns_error       text not null default '',
    dns_checked_at  timestamptz,
    smtp_status     text not null default '' check (smtp_status in ('', 'normal', 'catch_all', 'unknown')),
    smtp_note       text not null default '',
    smtp_checked_at timestamptz,
    updated_at      timestamptz not null default now()
);

-- 2 email_checks ----------------------------------------------------------------------------------------------------
create table if not exists public.email_checks (
    id              bigint generated always as identity primary key,
    business_id     bigint not null references public.businesses (id) on delete cascade,
    email_raw       text not null,                    -- as collected
    raw_key         text not null,                    -- lower(btrim(email_raw)): one row per business + this
    email           text not null default '',         -- cleaned (mailto:, %20, dots removed, lower case)
    domain          text not null default '',
    is_primary      boolean not null default false,   -- = businesses.email
    is_current      boolean not null default true,    -- false = the business no longer has this email
    status          text not null check (status in ('valid', 'risky', 'invalid', 'unknown')),
    score           smallint not null check (score between 0 and 100),
    reasons         text[] not null default '{}',     -- codes, plain words in web/lib/emailCheck.ts
    kind            text not null default '',         -- role / personal / generic
    is_free         boolean not null default false,   -- gmail, bigpond ...
    domain_rel      text not null default '',         -- match / free / other / no_website
    shared_with     integer not null default 0,       -- other businesses with the same email
    shared_brands   integer not null default 0,       -- different organisations using it
    sources         text[] not null default '{}',     -- evidence: meta, uberall, website ...
    suggestion      text not null default '',         -- typo fix hint (shown only as a hint)
    dns_status      text not null default '',
    mx_provider     text not null default '',
    smtp_result     text not null default '',         -- '' / accepted / rejected / catch_all / unknown
    smtp_checked_at timestamptz,
    level           text not null check (level in ('offline', 'dns', 'smtp')),
    algo_version    smallint not null,
    checked_at      timestamptz not null default now(),
    prev_status     text not null default '',
    prev_score      smallint,
    unique (business_id, raw_key)
);
create index if not exists email_checks_current_status_idx on public.email_checks (status, score) where is_current;

-- 3 email_best ------------------------------------------------------------------------------------------------------
create table if not exists public.email_best (
    business_id  bigint primary key references public.businesses (id) on delete cascade,
    email        text not null default '',
    status       text not null check (status in ('valid', 'risky', 'invalid', 'unknown', 'none')),  -- none = no email any more
    score        smallint not null default 0 check (score between 0 and 100),
    emails       smallint not null default 0,         -- how many emails the business has
    valid_emails smallint not null default 0,
    checked_at   timestamptz not null default now()
);
create index if not exists email_best_status_idx on public.email_best (status);

-- 4 email_check_runs ------------------------------------------------------------------------------------------------
create table if not exists public.email_check_runs (
    id             bigint generated always as identity primary key,
    created_by     uuid,
    source         text not null default 'cli' check (source in ('cli', 'web', 'worker')),
    mode           text not null default 'new' check (mode in ('new', 'all')),
    level          text not null default 'dns' check (level in ('offline', 'dns', 'smtp')),
    status         text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed', 'stopped')),
    step           text not null default '',
    pairs_total    integer not null default 0,
    pairs_done     integer not null default 0,
    domains_total  integer not null default 0,
    domains_done   integer not null default 0,
    counts         jsonb not null default '{}',
    algo_version   smallint,
    error          text not null default '',
    stop_requested boolean not null default false,
    claimed_by     text not null default '',
    created_at     timestamptz not null default now(),
    started_at     timestamptz,
    heartbeat_at   timestamptz,
    finished_at    timestamptz
);
-- only ONE check waiting or running at a time
create unique index if not exists email_check_runs_one_active on public.email_check_runs ((true))
    where status in ('queued', 'running');

-- 5 security: everyone logged in may read results; runs only admins; nobody writes through the API --------------
alter table public.email_domains enable row level security;
alter table public.email_checks enable row level security;
alter table public.email_best enable row level security;
alter table public.email_check_runs enable row level security;
do $$ begin
    if not exists (select 1 from pg_policies where tablename = 'email_domains' and policyname = 'email_domains_read') then
        create policy email_domains_read on public.email_domains for select to authenticated using (true);
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_checks' and policyname = 'email_checks_read') then
        create policy email_checks_read on public.email_checks for select to authenticated using (true);
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_best' and policyname = 'email_best_read') then
        create policy email_best_read on public.email_best for select to authenticated using (true);
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_check_runs' and policyname = 'email_check_runs_read') then
        create policy email_check_runs_read on public.email_check_runs for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_domains, public.email_checks, public.email_best, public.email_check_runs from anon;
grant select on public.email_domains, public.email_checks, public.email_best, public.email_check_runs to authenticated;

-- 6 views -----------------------------------------------------------------------------------------------------------
-- done / remaining: every business + email pair of today (from businesses.email + emails), joined to its result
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
)
select
    count(*)::int                                                                                       as pairs_total,
    (count(*) filter (where j.status in ('valid', 'risky', 'invalid') and j.algo_version >= ver.v))::int as pairs_done,
    (count(*) filter (where j.status is null))::int                                                     as never_checked,
    (count(*) filter (where j.status = 'unknown'))::int                                                 as needs_retry,
    (count(*) filter (where j.status in ('valid', 'risky', 'invalid') and j.algo_version < ver.v))::int  as old_version,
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
    (select count(*) from public.email_domains where dns_status = 'error')::int                         as domains_failed,
    (select max(checked_at) from public.email_checks)                                                   as last_checked_at,
    max(ver.v)::int                                                                                     as algo_version
from j cross join ver;

create or replace view public.email_check_reason_counts with (security_invoker = true) as
select r.reason, c.status, count(*)::int as emails
from public.email_checks c
cross join lateral unnest(c.reasons) as r(reason)
where c.is_current
group by r.reason, c.status;

create or replace view public.email_check_provider_counts with (security_invoker = true) as
select coalesce(nullif(c.mx_provider, ''), '(none)') as provider, count(*)::int as emails,
       (count(*) filter (where c.status = 'valid'))::int as valid
from public.email_checks c
where c.is_current
group by 1;

revoke all on public.email_check_progress, public.email_check_reason_counts, public.email_check_provider_counts from anon;
grant select on public.email_check_progress, public.email_check_reason_counts, public.email_check_provider_counts to authenticated;

-- 7 admin buttons ---------------------------------------------------------------------------------------------------
create or replace function public.email_check_request(p_mode text default 'new', p_level text default 'dns')
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_id bigint;
begin
    if not public.is_admin() then raise exception 'only admins can start an email check'; end if;
    if coalesce(p_mode, '') not in ('new', 'all') then raise exception 'mode must be new or all'; end if;
    if coalesce(p_level, '') not in ('offline', 'dns', 'smtp') then raise exception 'level must be offline, dns or smtp'; end if;
    update public.email_check_runs set status = 'failed', finished_at = now(),
           error = 'no sign of life for 10 minutes (the program was closed or the PC slept)'
     where status = 'running' and coalesce(heartbeat_at, started_at, created_at) < now() - interval '10 minutes';
    if exists (select 1 from public.email_check_runs where status in ('queued', 'running')) then
        raise exception 'an email check is already waiting or running';
    end if;
    insert into public.email_check_runs (created_by, source, mode, level, status, step)
    values (auth.uid(), 'web', p_mode, p_level, 'queued', 'waiting for the engine on the PC')
    returning id into v_id;
    return v_id;
end $$;

create or replace function public.email_check_stop(p_id bigint)
returns text
language plpgsql
security definer
set search_path = ''
as $$
begin
    if not public.is_admin() then raise exception 'only admins can stop an email check'; end if;
    update public.email_check_runs set status = 'stopped', step = 'stopped before it started', finished_at = now()
     where id = p_id and status = 'queued';
    if found then return 'stopped'; end if;
    update public.email_check_runs set stop_requested = true where id = p_id and status = 'running';
    if found then return 'stopping'; end if;
    return 'not running';
end $$;

revoke all on function public.email_check_request(text, text) from public, anon;
revoke all on function public.email_check_stop(bigint) from public, anon;
grant execute on function public.email_check_request(text, text) to authenticated;
grant execute on function public.email_check_stop(bigint) to authenticated;

commit;
