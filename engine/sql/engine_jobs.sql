-- =====================================================================================================
-- engine_jobs.sql - Phase U: admins, job queue, worker heartbeat, per-location status. Run it yourself in the
-- Supabase SQL editor AFTER docs/supabase_schema.sql, loader/loader_setup.sql and engine/sql/engine_schema_1.sql.
--
-- ADD-ONLY: new tables / functions / triggers / indexes / one view / read+write rules for the NEW tables.
-- No DROP, no DELETE, no TRUNCATE, no change to any existing column or row. ("truncate" appears only inside
-- REVOKE statements = taking that right AWAY from logged-in users.) The only INSERT is the one default row of
-- engine_settings (ON CONFLICT DO NOTHING).
-- Safe to run twice (IF NOT EXISTS / CREATE OR REPLACE / policy-exists checks).
-- Hinglish explanation: engine/PLAN_UI.md. No keys, passwords, e-mails or project URLs are in this file.
-- UNTESTED here (no Postgres on this computer); "python engine/engine.py --check" reports what is missing.
-- =====================================================================================================

begin;

-- -----------------------------------------------------------------------------------------------------
-- 1. admins: who may use the admin pages (add people yourself, see the bottom of this file)
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.admins (
    user_id   uuid primary key references auth.users (id) on delete cascade,
    note      text not null default '',
    added_at  timestamptz not null default now()
);

-- true when the logged-in user is in admins. SECURITY DEFINER so policies can use it without exposing the table.
create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select exists (select 1 from public.admins a where a.user_id = (select auth.uid()));
$$;
revoke all on function public.is_admin() from public, anon;
grant execute on function public.is_admin() to authenticated, service_role;

-- -----------------------------------------------------------------------------------------------------
-- 2. engine_settings: one row of settings the admin may edit (size limit can never be set above 400 MB)
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.engine_settings (
    id                        smallint primary key default 1 check (id = 1),
    size_limit_mb             numeric not null default 400 check (size_limit_mb > 0 and size_limit_mb <= 400),
    max_tile_w                numeric not null default 3.5 check (max_tile_w > 0 and max_tile_w <= 10),
    max_tile_h                numeric not null default 2.5 check (max_tile_h > 0 and max_tile_h <= 10),
    margin_deg                numeric not null default 0.25 check (margin_deg >= 0 and margin_deg <= 2),
    poll_seconds              integer not null default 10 check (poll_seconds between 5 and 600),
    est_startup_min_per_tile  numeric not null default 3,      -- each download call needs ~3 min before data flows
    est_data_min_full_tile    numeric not null default 10,     -- ~10 min of data for a full 3.5 x 2.5 tile
    est_mb_per_1000_rows      numeric not null default 2.5,    -- updated by the worker after real loads
    est_rows_per_location     numeric not null default 120,    -- fallback when a country has no finished location yet
    updated_at                timestamptz not null default now()
);
insert into public.engine_settings (id) values (1) on conflict (id) do nothing;

-- -----------------------------------------------------------------------------------------------------
-- 3. jobs: one row per piece of work created in the browser; the worker on your PC runs it
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.jobs (
    id                  bigint generated always as identity primary key,
    created_by          uuid references auth.users (id) on delete set null default auth.uid(),
    type                text not null check (type in ('overture', 'google', 'both')),
    keyword_id          bigint references public.keywords (id) on delete set null,
    keyword_text        text not null default '',          -- keyword as typed (if it is not in keywords yet)
    selection           jsonb not null default '{}',       -- what was selected: {"ids":[...]} or {"filter":{...}} (for display)
    settings            jsonb not null default '{}',       -- per-job options
    estimate            jsonb not null default '{}',       -- what the Run panel showed before you confirmed
    status              text not null default 'queued'
                        check (status in ('queued', 'running', 'paused', 'cancelled', 'done', 'failed')),
    locations_total     integer not null default 0 check (locations_total >= 0),
    locations_done      integer not null default 0 check (locations_done >= 0),
    locations_failed    integer not null default 0 check (locations_failed >= 0),
    tiles_total         integer not null default 0,
    tiles_done          integer not null default 0,
    rows_loaded         integer not null default 0,
    db_size_mb_before   numeric,
    db_size_mb_after    numeric,
    progress_text       text not null default '',          -- e.g. "downloading tile 1/2"
    error               text not null default '',
    claimed_by          text not null default '',          -- worker name
    claim_token         uuid,
    heartbeat_at        timestamptz,
    created_at          timestamptz not null default now(),
    started_at          timestamptz,
    finished_at         timestamptz,
    updated_at          timestamptz not null default now()
);
create index if not exists jobs_queue on public.jobs (created_at, id) where status = 'queued';
create index if not exists jobs_status on public.jobs (status, created_at desc);

-- -----------------------------------------------------------------------------------------------------
-- 4. job_locations: one row per location of a job (its own Overture / Google status and counts)
--    status values: skip (not part of this job) / pending / running / done / already_done / failed /
--                   cancelled / not_implemented (Google until phase C)
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.job_locations (
    job_id           bigint not null references public.jobs (id) on delete cascade,
    location_id      bigint not null references public.locations (id) on delete cascade,
    overture_status  text not null default 'pending' check (overture_status in
                     ('skip', 'pending', 'running', 'done', 'already_done', 'failed', 'cancelled', 'not_implemented')),
    google_status    text not null default 'skip' check (google_status in
                     ('skip', 'pending', 'running', 'done', 'already_done', 'failed', 'cancelled', 'not_implemented')),
    overture_rows    integer not null default 0,
    google_rows      integer not null default 0,
    matched          integer not null default 0,
    error            text not null default '',
    updated_at       timestamptz not null default now(),
    primary key (job_id, location_id)
);
create index if not exists job_locations_location on public.job_locations (location_id);
create index if not exists job_locations_open on public.job_locations (job_id)
    where overture_status in ('pending', 'running') or google_status in ('pending', 'running');

-- -----------------------------------------------------------------------------------------------------
-- 5. engine_heartbeat: the worker writes "I am alive" here every few seconds (online / offline badge)
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.engine_heartbeat (
    worker_name     text primary key,
    last_seen       timestamptz not null default now(),
    state           text not null default 'idle' check (state in ('idle', 'working', 'paused', 'error', 'stopped')),
    current_job_id  bigint references public.jobs (id) on delete set null,
    message         text not null default '',
    app_version     text not null default '',
    started_at      timestamptz not null default now()
);

-- -----------------------------------------------------------------------------------------------------
-- 6. location_stats + view location_status: ONE row per location, ready to show (no heavy joins per page)
--    The worker writes the truth (overture_release, counts, google_done_at); the trigger below writes the
--    "queued / running" marks when jobs are created or run. The view is a plain 1:1 join.
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.location_stats (
    location_id       bigint primary key references public.locations (id) on delete cascade,
    overture_release  text,                                -- set = Overture done (point inside a finished tile)
    overture_active   text not null default '' check (overture_active in ('', 'queued', 'running')),
    google_done_at    timestamptz,                         -- set = Google done (phase C)
    google_active     text not null default '' check (google_active in ('', 'queued', 'running')),
    overture_rows     integer not null default 0,
    google_rows       integer not null default 0,
    matched           integer not null default 0,
    last_job_id       bigint references public.jobs (id) on delete set null,
    updated_at        timestamptz not null default now()
);

create or replace view public.location_status with (security_invoker = true) as
select l.id as location_id, l.country, l.state, l.city, l.postcode, l.district, l.latitude, l.longitude,
       l.coord_flag,
       coalesce(nullif(s.overture_active, ''),
                case when s.overture_release is not null then 'done' else 'not done' end) as overture_status,
       s.overture_release,
       coalesce(nullif(s.google_active, ''),
                case when s.google_done_at is not null then 'done' else 'not done' end) as google_status,
       coalesce(s.overture_rows, 0) as overture_rows,
       coalesce(s.google_rows, 0)   as google_rows,
       coalesce(s.matched, 0)       as matched,
       s.last_job_id,
       s.updated_at as stats_updated_at
from public.locations l
left join public.location_stats s on s.location_id = l.id;

-- speed for 40,000+ locations: filter by country/state, order by postcode/city, search by name
create index if not exists locations_country_state_pc on public.locations (country, state, postcode, city);
create index if not exists locations_city_trgm on public.locations using gin (city extensions.gin_trgm_ops);

-- -----------------------------------------------------------------------------------------------------
-- 7. triggers
-- -----------------------------------------------------------------------------------------------------
-- 7a. job_locations -> location_stats "queued / running" marks (only for the part the job covers)
create or replace function public.job_locations_sync()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.location_stats as s (location_id, overture_active, google_active, last_job_id, updated_at)
    values (new.location_id,
            case new.overture_status when 'pending' then 'queued' when 'running' then 'running' else '' end,
            case new.google_status   when 'pending' then 'queued' when 'running' then 'running' else '' end,
            new.job_id, now())
    on conflict (location_id) do update set
        overture_active = case when new.overture_status = 'skip' then s.overture_active else excluded.overture_active end,
        google_active   = case when new.google_status   = 'skip' then s.google_active   else excluded.google_active end,
        last_job_id     = excluded.last_job_id,
        updated_at      = now();
    return new;
end
$$;
revoke all on function public.job_locations_sync() from public, anon, authenticated;
create or replace trigger job_locations_sync after insert or update of overture_status, google_status
    on public.job_locations for each row execute function public.job_locations_sync();

-- 7b. jobs: the web may only pause / cancel / resume; when a job is cancelled its open locations are closed too
create or replace function public.jobs_guard()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    -- the role of the web request (inside SECURITY DEFINER current_user would be the owner, so read the login's role)
    if coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role', '') = 'authenticated'
       and new.status is distinct from old.status then
        if not ((old.status in ('queued', 'running') and new.status in ('paused', 'cancelled'))
             or (old.status = 'paused' and new.status in ('queued', 'cancelled'))) then
            raise exception 'job %: changing status % -> % is not allowed from the web', old.id, old.status, new.status;
        end if;
    end if;
    if new.status = 'cancelled' and old.status is distinct from 'cancelled' then
        update public.job_locations
           set overture_status = case when overture_status in ('pending', 'running') then 'cancelled' else overture_status end,
               google_status   = case when google_status   in ('pending', 'running') then 'cancelled' else google_status end,
               updated_at = now()
         where job_id = new.id
           and (overture_status in ('pending', 'running') or google_status in ('pending', 'running'));
        new.finished_at := coalesce(new.finished_at, now());
    end if;
    new.updated_at := now();
    return new;
end
$$;
revoke all on function public.jobs_guard() from public, anon, authenticated;
create or replace trigger jobs_guard before update on public.jobs
    for each row execute function public.jobs_guard();

create or replace trigger set_updated_at before update on public.engine_settings
    for each row execute function public.set_updated_at();

-- -----------------------------------------------------------------------------------------------------
-- 8. functions for the worker and the Run panel
-- -----------------------------------------------------------------------------------------------------
-- 8a. claim the oldest queued job; two workers can never get the same job (row lock + SKIP LOCKED)
create or replace function public.engine_claim_job(p_worker text)
returns setof public.jobs
language plpgsql
security invoker
set search_path = ''
as $$
declare
    j public.jobs;
begin
    select * into j from public.jobs
     where status = 'queued'
     order by created_at, id
     limit 1
     for update skip locked;
    if not found then
        return;
    end if;
    update public.jobs
       set status = 'running', claimed_by = p_worker, claim_token = gen_random_uuid(),
           started_at = coalesce(started_at, now()), heartbeat_at = now(), error = ''
     where id = j.id
    returning * into j;
    return next j;
end
$$;
revoke all on function public.engine_claim_job(text) from public, anon, authenticated;
grant execute on function public.engine_claim_job(text) to service_role;

-- 8b. summary of a selection for the Run panel's ESTIMATE (read-only). Selection = list of ids OR the same
--     filter the locations page uses. Flagged points (outside_state / shared_point) are not used for the bbox.
create or replace function public.engine_selection_summary(
    p_ids bigint[] default null, p_country text default null, p_state text default null,
    p_search text default null, p_overture text default null, p_google text default null)
returns table (
    locations integer, locations_for_bbox integer, overture_done integer, overture_rows_known bigint,
    min_lat double precision, max_lat double precision, min_lng double precision, max_lng double precision,
    countries text[])
language sql
stable
security invoker
set search_path = ''
as $$
    with sel as (
        select v.* from public.location_status v
        where (p_ids is not null and v.location_id = any (p_ids))
           or (p_ids is null
               and (p_country is null or v.country = p_country)
               and (p_state is null or v.state = p_state)
               and (p_search is null or v.city ilike '%' || p_search || '%' or v.postcode ilike p_search || '%')
               and (p_overture is null or v.overture_status = p_overture)
               and (p_google is null or v.google_status = p_google))
    ), good as (
        select * from sel where coord_flag not like '%outside_state%' and coord_flag not like '%shared_point%'
    )
    select (select count(*) from sel)::integer,
           (select count(*) from good)::integer,
           (select count(*) from sel where overture_release is not null)::integer,
           (select coalesce(sum(overture_rows), 0) from sel)::bigint,
           (select min(latitude) from good), (select max(latitude) from good),
           (select min(longitude) from good), (select max(longitude) from good),
           (select coalesce(array_agg(distinct country), '{}') from sel);
$$;
revoke all on function public.engine_selection_summary(bigint[], text, text, text, text, text) from public, anon;
grant execute on function public.engine_selection_summary(bigint[], text, text, text, text, text) to authenticated, service_role;

-- -----------------------------------------------------------------------------------------------------
-- 9. security (Row Level Security)
--    read:  location_stats for every logged-in user (like the other data); admins / jobs / job_locations /
--           engine_heartbeat / engine_settings only for admins (admins: each user sees only their own row)
--    write: admins may create jobs (+ their job_locations), pause / cancel / resume jobs, edit engine_settings.
--           Everything else is written only by the worker on your PC (service role, skips RLS).
-- -----------------------------------------------------------------------------------------------------
do $$
declare
    t text;
begin
    foreach t in array array['admins', 'engine_settings', 'jobs', 'job_locations', 'engine_heartbeat', 'location_stats']
    loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on table public.%I from anon', t);
        execute format('revoke insert, update, delete, truncate on table public.%I from authenticated', t);
        execute format('grant select on table public.%I to authenticated', t);
    end loop;
end
$$;
revoke all on public.location_status from anon;
grant select on public.location_status to authenticated;

-- column-limited write rights for logged-in users (the policies below decide WHO: only admins)
grant insert (type, keyword_id, keyword_text, selection, settings, estimate, locations_total) on public.jobs to authenticated;
grant update (status, settings) on public.jobs to authenticated;
grant insert (job_id, location_id, overture_status, google_status) on public.job_locations to authenticated;
grant update (size_limit_mb, max_tile_w, max_tile_h, margin_deg, poll_seconds) on public.engine_settings to authenticated;

do $$
begin
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'admins' and policyname = 'admins_read_own') then
        create policy admins_read_own on public.admins for select to authenticated
            using (user_id = (select auth.uid()));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'location_stats' and policyname = 'location_stats_read_logged_in') then
        create policy location_stats_read_logged_in on public.location_stats for select to authenticated using (true);
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'engine_settings' and policyname = 'engine_settings_admin_read') then
        create policy engine_settings_admin_read on public.engine_settings for select to authenticated
            using ((select public.is_admin()));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'engine_settings' and policyname = 'engine_settings_admin_update') then
        create policy engine_settings_admin_update on public.engine_settings for update to authenticated
            using ((select public.is_admin())) with check ((select public.is_admin()));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'engine_heartbeat' and policyname = 'engine_heartbeat_admin_read') then
        create policy engine_heartbeat_admin_read on public.engine_heartbeat for select to authenticated
            using ((select public.is_admin()));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'jobs' and policyname = 'jobs_admin_read') then
        create policy jobs_admin_read on public.jobs for select to authenticated
            using ((select public.is_admin()));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'jobs' and policyname = 'jobs_admin_create') then
        create policy jobs_admin_create on public.jobs for insert to authenticated
            with check ((select public.is_admin()) and created_by = (select auth.uid()) and status = 'queued');
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'jobs' and policyname = 'jobs_admin_pause_cancel') then
        create policy jobs_admin_pause_cancel on public.jobs for update to authenticated
            using ((select public.is_admin()))
            with check ((select public.is_admin()) and status in ('queued', 'paused', 'cancelled'));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'job_locations' and policyname = 'job_locations_admin_read') then
        create policy job_locations_admin_read on public.job_locations for select to authenticated
            using ((select public.is_admin()));
    end if;
    if not exists (select 1 from pg_catalog.pg_policies where schemaname = 'public' and tablename = 'job_locations' and policyname = 'job_locations_admin_create') then
        create policy job_locations_admin_create on public.job_locations for insert to authenticated
            with check ((select public.is_admin())
                        and overture_status in ('pending', 'skip') and google_status in ('pending', 'skip')
                        and exists (select 1 from public.jobs j
                                    where j.id = job_locations.job_id and j.status = 'queued' and j.created_by = (select auth.uid())));
    end if;
end
$$;

commit;

-- =====================================================================================================
-- NOT RUN automatically. Make yourself an admin (replace the e-mail with the one you log in with), run once:
--   insert into public.admins (user_id, note)
--   select id, 'owner' from auth.users where email = 'YOUR-LOGIN-EMAIL' on conflict (user_id) do nothing;
-- Check:  select a.user_id, u.email from public.admins a join auth.users u on u.id = a.user_id;
-- =====================================================================================================
