-- =====================================================================================================
-- engine_schema_1.sql - additions for the ENGINE (Phase A). Run it yourself in the Supabase SQL editor,
-- AFTER docs/supabase_schema.sql and loader/loader_setup.sql.
--
-- This file ONLY ADDS: new columns (ADD COLUMN IF NOT EXISTS), new tables (CREATE TABLE IF NOT EXISTS),
-- new indexes (IF NOT EXISTS), one new read-only function and read rules for the new tables.
-- No DROP, no DELETE, no TRUNCATE, no UPDATE, no change to any existing column or row.
-- Safe to run twice: every statement checks first whether the thing already exists.
-- Hinglish explanation of every change: engine/sql/engine_schema_1_explained.md
-- No keys, passwords or project URLs are in this file.
-- UNTESTED here (no Postgres on this computer); the engine's "--check" tells you if anything is missing.
-- =====================================================================================================

begin;

-- -----------------------------------------------------------------------------------------------------
-- 1. locations: four new columns (existing columns unchanged)
-- -----------------------------------------------------------------------------------------------------
alter table public.locations add column if not exists accuracy    smallint;                         -- GeoNames accuracy (1 = rough ... 6 = exact)
alter table public.locations add column if not exists coord_flag  text not null default '';         -- '' = ok, else e.g. 'shared_point', 'outside_state', 'remote', 'state_filled'
alter table public.locations add column if not exists state_code  text not null default '';         -- the file's own code (AU 'ACT', NZ 'E7', US 'TX')
alter table public.locations add column if not exists source_file text not null default '';         -- e.g. 'NZ.xlsx'

-- -----------------------------------------------------------------------------------------------------
-- 2. overture_tiles: one row per finished Overture download tile
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.overture_tiles (
    id             bigint generated always as identity primary key,
    release        text not null,                      -- e.g. '2026-12-16.0'
    country        text not null default '',           -- 'AU', 'NZ', 'US'
    w              double precision not null check (w between -180 and 180),
    s              double precision not null check (s between -90 and 90),
    e              double precision not null check (e between -180 and 180),
    n              double precision not null check (n between -90 and 90),
    records        integer not null default 0 check (records >= 0),
    bytes          bigint not null default 0 check (bytes >= 0),
    local_file     text not null default '',           -- path on your PC, relative to the project folder
    seconds        integer,
    command        text not null default '',
    finished_at    timestamptz,
    registered_at  timestamptz not null default now(),
    unique (release, w, s, e, n),
    check (w < e and s < n)
);
create index if not exists overture_tiles_release on public.overture_tiles (release);

-- -----------------------------------------------------------------------------------------------------
-- 3. overture_area_runs: one row per engine Overture run (what was loaded, database size before / after)
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.overture_area_runs (
    id                 bigint generated always as identity primary key,
    release            text not null,
    country            text not null default '',
    selection          jsonb not null default '{}',     -- what you chose (country, state, postcodes ...)
    bbox               double precision[] not null default '{}',   -- W, S, E, N
    tile_ids           bigint[] not null default '{}',  -- overture_tiles.id
    local_parquet      text not null default '',        -- processed file on your PC
    rows_in_area       integer,
    rows_loaded        integer,
    raw_in_db          boolean not null default false,  -- false = raw JSON NOT stored in source_records (kept on your PC)
    db_size_mb_before  numeric,
    db_size_mb_after   numeric,
    status             text not null default 'running' check (status in ('running', 'done', 'failed', 'refused')),
    note               text not null default '',
    started_at         timestamptz not null default now(),
    finished_at        timestamptz
);

-- -----------------------------------------------------------------------------------------------------
-- 4. keyword_profiles: a keyword -> several final categories + optional name words
-- -----------------------------------------------------------------------------------------------------
create table if not exists public.keyword_profiles (
    keyword_id         bigint primary key references public.keywords (id) on delete cascade,
    final_category_ids text[] not null default '{}',    -- e.g. {G0712,O0345}
    name_words         text[] not null default '{}',    -- e.g. {psycholog,counsel}
    exclude_words      text[] not null default '{}',
    note               text not null default '',
    updated_at         timestamptz not null default now()
);
create or replace trigger set_updated_at before update on public.keyword_profiles
    for each row execute function public.set_updated_at();

-- -----------------------------------------------------------------------------------------------------
-- 5. business_keywords: how the business was linked to the keyword (existing rows get 'google_search')
-- -----------------------------------------------------------------------------------------------------
alter table public.business_keywords add column if not exists match_via text not null default 'google_search'
    check (match_via in ('google_search', 'overture_category', 'overture_name'));

-- -----------------------------------------------------------------------------------------------------
-- 6. businesses: which location a business belongs to (for the counts per location). Empty for now.
-- -----------------------------------------------------------------------------------------------------
alter table public.businesses add column if not exists location_id bigint
    references public.locations (id) on delete set null;
create index if not exists businesses_location on public.businesses (location_id) where merged_into_id is null;

-- -----------------------------------------------------------------------------------------------------
-- Extra A. engine_location_status: the status table in one call (READ-ONLY function)
--   Overture: done when the location's point lies inside a finished tile (of p_release, or of any release)
--   Google:   from tasks (of p_keyword_id, or of any keyword): any 'collecting' = running, any 'done'/'covered' = done
--   Counts:   businesses linked by location_id (rows merged away are not counted)
-- -----------------------------------------------------------------------------------------------------
create or replace function public.engine_location_status(
    p_country text, p_state text default null, p_keyword_id bigint default null, p_release text default null)
returns table (
    location_id bigint, country text, state text, city text, postcode text,
    latitude double precision, longitude double precision, coord_flag text,
    overture_release text, google_status text,
    overture_rows integer, google_rows integer, matched integer)
language sql
stable
security invoker
set search_path = ''
as $$
    with loc as (
        select l.id, l.country, l.state, l.city, l.postcode, l.latitude, l.longitude, l.coord_flag
        from public.locations l
        where l.country = p_country and (p_state is null or l.state = p_state)
    ), ov as (
        select loc.id, max(t.release) as rel
        from loc join public.overture_tiles t
          on loc.longitude between t.w and t.e and loc.latitude between t.s and t.n
        where p_release is null or t.release = p_release
        group by loc.id
    ), tk as (
        select t.location_id,
               bool_or(t.status = 'collecting') as running,
               bool_or(t.status in ('done', 'covered')) as done
        from public.tasks t join loc on loc.id = t.location_id
        where p_keyword_id is null or t.keyword_id = p_keyword_id
        group by t.location_id
    ), cnt as (
        select b.location_id,
               count(*) filter (where b.source in ('overture', 'both'))::integer as o,
               count(*) filter (where b.source in ('google', 'both'))::integer as g,
               count(*) filter (where b.source = 'both')::integer as m
        from public.businesses b join loc on loc.id = b.location_id
        where b.merged_into_id is null
        group by b.location_id
    )
    select loc.id, loc.country, loc.state, loc.city, loc.postcode, loc.latitude, loc.longitude, loc.coord_flag,
           ov.rel,
           case when tk.running then 'running' when tk.done then 'done' else 'not done' end,
           coalesce(cnt.o, 0), coalesce(cnt.g, 0), coalesce(cnt.m, 0)
    from loc
    left join ov on ov.id = loc.id
    left join tk on tk.location_id = loc.id
    left join cnt on cnt.location_id = loc.id
    order by loc.state, loc.postcode, loc.city;
$$;
revoke all on function public.engine_location_status(text, text, bigint, text) from public, anon;
grant execute on function public.engine_location_status(text, text, bigint, text) to authenticated, service_role;

-- -----------------------------------------------------------------------------------------------------
-- Extra B. Security for the 3 new tables (same rule as all other tables): logged-in users may READ;
--          nobody writes through the public API (the engine writes with the service role on your PC).
-- -----------------------------------------------------------------------------------------------------
do $$
declare
    t text;
begin
    foreach t in array array['overture_tiles', 'overture_area_runs', 'keyword_profiles']
    loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on table public.%I from anon', t);
        execute format('revoke insert, update, delete, truncate on table public.%I from authenticated', t);
        execute format('grant select on table public.%I to authenticated', t);
        if not exists (select 1 from pg_catalog.pg_policies
                       where schemaname = 'public' and tablename = t and policyname = t || '_read_logged_in') then
            execute format('create policy %I on public.%I for select to authenticated using (true)',
                           t || '_read_logged_in', t);
        end if;
    end loop;
end
$$;

commit;
