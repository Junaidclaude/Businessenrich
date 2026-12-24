-- email_check_2.sql : EMAIL VERIFY JOBS (additions only: 3 new tables, 3 admin functions)
-- Run:  python engine/run_sql.py engine/sql/email_check_2.sql --apply
-- Nothing that exists is changed (no column added to any existing table, nothing dropped or deleted).
--
--   email_verify_jobs        one row per "verify" request from Admin > Email check: a typed email, a pasted /
--                            uploaded list, or chosen companies (ticked rows / all rows of a keyword or category).
--                            Live progress (done / total) + Stop button, like email_check_runs, but MANY can wait
--                            in line (they run one after the other).
--   email_verify_items       one row per email of a typed / pasted / uploaded list: its result (status, score,
--                            reasons). Companies jobs need no items: their results go to email_checks / email_best.
--   email_checker_heartbeat  "the email checker on the PC is running" (engine/email_validate.py --serve, started by
--                            the worker). Its own table, so the Google / Overture "engine online" badge is not affected.
--   functions (admins only, used by the website buttons):
--       email_verify_emails(label, rows)   rows = [{"e": email, "c": company (optional), "w": website (optional)}], max 5,000
--       email_verify_companies(label, ids) business ids, max 20,000
--       email_verify_stop(id)
-- Written by engine/email_validate.py (direct database connection from engine/.env). The website only reads,
-- except the three admin functions, which only add / stop a job.
begin;

-- 1 email_verify_jobs -----------------------------------------------------------------------------------------------
create table if not exists public.email_verify_jobs (
    id             bigint generated always as identity primary key,
    created_by     uuid,
    kind           text not null check (kind in ('emails', 'companies')),
    label          text not null default '',
    status         text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed', 'stopped')),
    business_ids   bigint[] not null default '{}',
    step           text not null default '',
    pairs_total    integer not null default 0,
    pairs_done     integer not null default 0,
    domains_total  integer not null default 0,
    domains_done   integer not null default 0,
    counts         jsonb not null default '{}',
    error          text not null default '',
    stop_requested boolean not null default false,
    claimed_by     text not null default '',
    created_at     timestamptz not null default now(),
    started_at     timestamptz,
    heartbeat_at   timestamptz,
    finished_at    timestamptz
);
create index if not exists email_verify_jobs_open_idx on public.email_verify_jobs (id) where status in ('queued', 'running');

-- 2 email_verify_items ----------------------------------------------------------------------------------------------
create table if not exists public.email_verify_items (
    id           bigint generated always as identity primary key,
    job_id       bigint not null references public.email_verify_jobs (id) on delete cascade,
    pos          integer not null,
    email_raw    text not null,
    company      text not null default '',
    website      text not null default '',
    email        text not null default '',
    domain       text not null default '',
    status       text not null default 'pending' check (status in ('pending', 'valid', 'risky', 'invalid', 'unknown')),
    score        smallint not null default 0 check (score between 0 and 100),
    reasons      text[] not null default '{}',
    kind         text not null default '',
    is_free      boolean not null default false,
    suggestion   text not null default '',
    dns_status   text not null default '',
    mx_provider  text not null default '',
    in_db        integer not null default 0,
    in_db_note   text not null default '',
    checked_at   timestamptz,
    unique (job_id, pos)
);
create index if not exists email_verify_items_job_status_idx on public.email_verify_items (job_id, status);

-- 3 email_checker_heartbeat -----------------------------------------------------------------------------------------
create table if not exists public.email_checker_heartbeat (
    name       text primary key,
    last_seen  timestamptz not null default now(),
    state      text not null default 'idle' check (state in ('idle', 'working', 'stopped', 'error')),
    message    text not null default '',
    started_at timestamptz not null default now()
);

-- 4 security: only admins read these; nobody writes through the API (the functions below add / stop jobs) --------
alter table public.email_verify_jobs enable row level security;
alter table public.email_verify_items enable row level security;
alter table public.email_checker_heartbeat enable row level security;
do $$ begin
    if not exists (select 1 from pg_policies where tablename = 'email_verify_jobs' and policyname = 'email_verify_jobs_read') then
        create policy email_verify_jobs_read on public.email_verify_jobs for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_verify_items' and policyname = 'email_verify_items_read') then
        create policy email_verify_items_read on public.email_verify_items for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_checker_heartbeat' and policyname = 'email_checker_heartbeat_read') then
        create policy email_checker_heartbeat_read on public.email_checker_heartbeat for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_verify_jobs, public.email_verify_items, public.email_checker_heartbeat from anon;
grant select on public.email_verify_jobs, public.email_verify_items, public.email_checker_heartbeat to authenticated;

-- 5 admin buttons ---------------------------------------------------------------------------------------------------
-- a typed email, or a pasted / uploaded list: rows = [{"e": "info@x.com", "c": "Company (optional)", "w": "x.com (optional)"}]
create or replace function public.email_verify_emails(p_label text, p_rows jsonb)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_id bigint;
    v_n  integer;
begin
    if not public.is_admin() then raise exception 'only admins can verify emails'; end if;
    if p_rows is null or jsonb_typeof(p_rows) <> 'array' then raise exception 'rows must be a list'; end if;
    select count(*) into v_n from jsonb_array_elements(p_rows) as r(v) where btrim(coalesce(r.v ->> 'e', '')) <> '';
    if v_n = 0 then raise exception 'no email given'; end if;
    if v_n > 5000 then raise exception 'at most 5,000 emails per list (this one has %)', v_n; end if;
    if (select count(*) from public.email_verify_jobs where status = 'queued') >= 50 then
        raise exception '50 lists are already waiting: let the email checker finish some first';
    end if;
    insert into public.email_verify_jobs (created_by, kind, label, pairs_total, step)
    values (auth.uid(), 'emails', left(btrim(coalesce(p_label, '')), 120), v_n, 'waiting for the email checker on the PC')
    returning id into v_id;
    insert into public.email_verify_items (job_id, pos, email_raw, company, website)
    select v_id, (row_number() over (order by r.ord))::int,
           left(btrim(r.v ->> 'e'), 320), left(btrim(coalesce(r.v ->> 'c', '')), 200), left(btrim(coalesce(r.v ->> 'w', '')), 300)
    from jsonb_array_elements(p_rows) with ordinality as r(v, ord)
    where btrim(coalesce(r.v ->> 'e', '')) <> '';
    return v_id;
end $$;

-- chosen companies (ticked rows, or every company of a keyword / category): their emails are checked again now
create or replace function public.email_verify_companies(p_label text, p_ids bigint[])
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_id  bigint;
    v_ids bigint[];
begin
    if not public.is_admin() then raise exception 'only admins can verify emails'; end if;
    select coalesce(array_agg(distinct x order by x), '{}') into v_ids from unnest(coalesce(p_ids, '{}')) as u(x) where x > 0;
    if cardinality(v_ids) = 0 then raise exception 'no company chosen'; end if;
    if cardinality(v_ids) > 20000 then raise exception 'at most 20,000 companies at once (this has %)', cardinality(v_ids); end if;
    if (select count(*) from public.email_verify_jobs where status = 'queued') >= 50 then
        raise exception '50 lists are already waiting: let the email checker finish some first';
    end if;
    insert into public.email_verify_jobs (created_by, kind, label, business_ids, step)
    values (auth.uid(), 'companies', left(btrim(coalesce(p_label, '')), 120), v_ids, 'waiting for the email checker on the PC')
    returning id into v_id;
    return v_id;
end $$;

create or replace function public.email_verify_stop(p_id bigint)
returns text
language plpgsql
security definer
set search_path = ''
as $$
begin
    if not public.is_admin() then raise exception 'only admins can stop an email check'; end if;
    update public.email_verify_jobs set status = 'stopped', step = 'cancelled before it started', finished_at = now()
     where id = p_id and status = 'queued';
    if found then return 'stopped'; end if;
    update public.email_verify_jobs set stop_requested = true where id = p_id and status = 'running';
    if found then return 'stopping'; end if;
    return 'not running';
end $$;

revoke all on function public.email_verify_emails(text, jsonb) from public, anon;
revoke all on function public.email_verify_companies(text, bigint[]) from public, anon;
revoke all on function public.email_verify_stop(bigint) from public, anon;
grant execute on function public.email_verify_emails(text, jsonb) to authenticated;
grant execute on function public.email_verify_companies(text, bigint[]) to authenticated;
grant execute on function public.email_verify_stop(bigint) to authenticated;

commit;
