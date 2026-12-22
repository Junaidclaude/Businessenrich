-- =====================================================================================================
-- engine_keywords_1.sql - PLAN_V2 phase K1: Google status per LOCATION x KEYWORD (Overture stays per location).
-- Only ADDs: 1 table, 1 view, 2 functions, permissions. No DROP TABLE / DELETE / TRUNCATE. Safe to run twice.
-- Run with: python engine/run_sql.py engine/sql/engine_keywords_1.sql --apply   (one transaction)
--
-- Hinglish:
--  1. keyword_location_stats : har (keyword, location) ke counts (Google rows, merged, people, email wale).
--  2. location_keyword_status: VIEW - har location x keyword ek row: Overture status (sab categories, per
--     location) + Google status SIRF us keyword ke liye (tasks table se: done / covered / queued / running /
--     failed / not done) + counts. Admin page isko keyword_id se filter karke padhega.
--  3. engine_mark_covered(keyword, km): jo location kisi 'done' search (same keyword) se <= km door hai aur
--     jiska apna task nahi hai, use 'covered' task milta hai (covered_by = wo search). Sirf INSERT.
--  4. engine_refresh_keyword_stats(keyword): business_keywords + businesses se counts dobara ginta hai.
--  Dono functions sirf service_role (engine) chala sakta hai; web app sirf view padhta hai (logged-in users).
-- No keys, e-mails or URLs in this file.
-- =====================================================================================================

-- 1. counts per keyword x location ------------------------------------------------------------------------
create table if not exists public.keyword_location_stats (
    keyword_id    bigint not null references public.keywords (id) on delete cascade,
    location_id   bigint not null references public.locations (id) on delete cascade,
    google_rows   integer not null default 0,     -- businesses found by this keyword (Google search), linked to the location
    matched       integer not null default 0,     -- of those: merged with Overture (source both)
    with_email    integer not null default 0,
    people        integer not null default 0,
    overture_rows integer,                        -- Overture rows matching the keyword profile (phase K3; null = not computed)
    updated_at    timestamptz not null default now(),
    primary key (keyword_id, location_id)
);
create index if not exists keyword_location_stats_location on public.keyword_location_stats (location_id);
alter table public.keyword_location_stats enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = 'keyword_location_stats'
                   and policyname = 'keyword_location_stats_read_logged_in') then
        create policy keyword_location_stats_read_logged_in on public.keyword_location_stats
            for select to authenticated using (true);
    end if;
end $$;
revoke all on table public.keyword_location_stats from anon;
revoke insert, update, delete, truncate on table public.keyword_location_stats from authenticated;
grant select on table public.keyword_location_stats to authenticated;

-- helpful index for "tasks of one keyword" lookups by location (tasks already has unique (keyword_id, location_id))
create index if not exists business_keywords_keyword_business on public.business_keywords (keyword_id, business_id);

-- 2. the status view: one row per location x keyword ------------------------------------------------------
create or replace view public.location_keyword_status with (security_invoker = true) as
select l.id as location_id, l.country, l.state, l.city, l.postcode, l.district, l.latitude, l.longitude,
       l.coord_flag,
       -- Overture: per location, all categories
       coalesce(nullif(s.overture_active, ''),
                case when s.overture_release is not null then 'done' else 'not done' end) as overture_status,
       s.overture_release,
       coalesce(s.overture_rows, 0) as overture_rows,
       -- Google: per location AND keyword
       k.id   as keyword_id,
       k.text as keyword,
       case t.status when 'waiting' then 'queued' when 'collecting' then 'running'
                     when 'done' then 'done' when 'covered' then 'covered' when 'failed' then 'failed'
                     else 'not done' end as google_status,
       t.id as task_id,
       t.finished_at as google_done_at,
       t.listings,
       t.covered_by_id,
       cl.id   as covered_by_location_id,
       cl.city as covered_by_city,
       t.covered_km,
       t.last_error as google_error,
       coalesce(ks.google_rows, 0) as kw_google_rows,
       coalesce(ks.matched, 0)     as kw_matched,
       coalesce(ks.with_email, 0)  as kw_with_email,
       coalesce(ks.people, 0)      as kw_people,
       ks.overture_rows            as kw_overture_rows,
       greatest(s.updated_at, ks.updated_at, t.updated_at) as stats_updated_at
from public.locations l
cross join public.keywords k
left join public.location_stats s on s.location_id = l.id
left join public.tasks t on t.keyword_id = k.id and t.location_id = l.id
left join public.tasks cb on cb.id = t.covered_by_id
left join public.locations cl on cl.id = cb.location_id
left join public.keyword_location_stats ks on ks.keyword_id = k.id and ks.location_id = l.id
where k.kind = 'KEYWORD';

revoke all on public.location_keyword_status from anon;
grant select on public.location_keyword_status to authenticated;

-- 3. covered: locations near a finished search of the same keyword ----------------------------------------
create or replace function public.engine_mark_covered(p_keyword_id bigint, p_km real)
returns integer
language sql
security invoker
set search_path = ''
as $$
    with done as (
        select t.id as task_id, dl.latitude, dl.longitude
        from public.tasks t
        join public.locations dl on dl.id = t.location_id
        where t.keyword_id = p_keyword_id and t.status = 'done' and dl.latitude is not null
    ), near as (
        select distinct on (l.id) l.id as location_id, d.task_id,
               111.32 * sqrt(power(l.latitude - d.latitude, 2) +
                             power((l.longitude - d.longitude) * cos(radians(l.latitude)), 2)) as km
        from public.locations l
        join done d on abs(l.latitude - d.latitude) < p_km / 100.0
                   and abs(l.longitude - d.longitude) < p_km / 60.0
        where l.coord_flag = ''
          and not exists (select 1 from public.tasks x where x.keyword_id = p_keyword_id and x.location_id = l.id)
        order by l.id, 111.32 * sqrt(power(l.latitude - d.latitude, 2) +
                                     power((l.longitude - d.longitude) * cos(radians(l.latitude)), 2))
    ), ins as (
        insert into public.tasks (keyword_id, location_id, status, covered_by_id, covered_km, finished_at)
        select p_keyword_id, n.location_id, 'covered', n.task_id, round(n.km::numeric, 2)::real, now()
        from near n
        where n.km <= p_km
        on conflict (keyword_id, location_id) do nothing
        returning 1
    )
    select count(*)::integer from ins;
$$;

-- 4. recount keyword_location_stats for one keyword (only rows that change are written) -------------------
create or replace function public.engine_refresh_keyword_stats(p_keyword_id bigint)
returns integer
language sql
security invoker
set search_path = ''
as $$
    with agg as (
        select b.location_id,
               count(*)::integer                                       as google_rows,
               (count(*) filter (where b.source = 'both'))::integer   as matched,
               (count(*) filter (where b.email <> ''))::integer       as with_email,
               coalesce(sum(pc.n), 0)::integer                         as people
        from public.business_keywords bk
        join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
        left join lateral (select count(*) as n from public.people p where p.business_id = b.id) pc on true
        where bk.keyword_id = p_keyword_id and bk.match_via = 'google_search' and b.location_id is not null
        group by b.location_id
    ), up as (
        insert into public.keyword_location_stats as s
            (keyword_id, location_id, google_rows, matched, with_email, people, updated_at)
        select p_keyword_id, a.location_id, a.google_rows, a.matched, a.with_email, a.people, now()
        from agg a
        on conflict (keyword_id, location_id) do update
            set google_rows = excluded.google_rows, matched = excluded.matched,
                with_email = excluded.with_email, people = excluded.people, updated_at = now()
            where (s.google_rows, s.matched, s.with_email, s.people)
                  is distinct from (excluded.google_rows, excluded.matched, excluded.with_email, excluded.people)
        returning 1
    ), zero as (
        update public.keyword_location_stats s
           set google_rows = 0, matched = 0, with_email = 0, people = 0, updated_at = now()
         where s.keyword_id = p_keyword_id and s.google_rows <> 0
           and not exists (select 1 from agg a where a.location_id = s.location_id)
        returning 1
    )
    select ((select count(*) from up) + (select count(*) from zero))::integer;
$$;

revoke all on function public.engine_mark_covered(bigint, real) from public, anon, authenticated;
revoke all on function public.engine_refresh_keyword_stats(bigint) from public, anon, authenticated;
grant execute on function public.engine_mark_covered(bigint, real) to service_role;
grant execute on function public.engine_refresh_keyword_stats(bigint) to service_role;

-- PostgREST: pick up the new table / view / functions
notify pgrst, 'reload schema';
