-- =====================================================================================================
-- engine_jobs_2.sql - four small functions for the admin pages. Run AFTER engine_jobs.sql.
-- ADD-ONLY (CREATE OR REPLACE FUNCTION + GRANT/REVOKE). No DROP / DELETE / TRUNCATE, no table or column change.
-- Safe to run twice. No keys, e-mails or URLs in this file. UNTESTED here (no Postgres on this computer).
--
-- Why (Hinglish):
--   1. engine_create_job: job + uski saari job_locations EK transaction mein bante hain. Pehle web do alag
--      inserts karta, aur worker beech mein job utha leta to baaki locations insert hi nahi hoti. Yeh function
--      logged-in user ke apne rights se chalta hai (SECURITY INVOKER), isliye admin policies hi decide karti hain.
--   2. engine_location_groups: country / state list + counts (filter dropdowns ke liye, tez).
--   3. engine_estimate_input: estimate ke liye har COUNTRY ka alag bbox (Nelson + ACT ek saath chune to ek bada
--      box Tasman Sea ke upar na bane), sirf jo locations abhi Overture done nahi hain.
--   4. engine_db_size_mb: database size, sirf admins ke liye (Run panel ka 400 MB check).
-- =====================================================================================================

begin;

-- 1. create a job and its locations atomically (the worker never sees a half-made job)
create or replace function public.engine_create_job(
    p_type text, p_keyword_text text default '', p_keyword_id bigint default null,
    p_ids bigint[] default null, p_country text default null, p_state text default null,
    p_search text default null, p_overture text default null, p_google text default null,
    p_selection jsonb default '{}', p_estimate jsonb default '{}', p_max integer default 20000)
returns bigint
language plpgsql
security invoker
set search_path = ''
as $$
declare
    v_id bigint;
    v_n integer;
    v_max integer := least(coalesce(p_max, 20000), 20000);
begin
    if not public.is_admin() then
        raise exception 'only admins can create jobs';
    end if;
    if p_type is null or p_type not in ('overture', 'google', 'both') then
        raise exception 'unknown job type: %', p_type;
    end if;
    select count(*) into v_n
      from public.location_status v
     where (p_ids is not null and v.location_id = any (p_ids))
        or (p_ids is null
            and (p_country is null or v.country = p_country)
            and (p_state is null or v.state = p_state)
            and (p_search is null or v.city ilike '%' || p_search || '%' or v.postcode ilike p_search || '%')
            and (p_overture is null or v.overture_status = p_overture)
            and (p_google is null or v.google_status = p_google));
    if v_n = 0 then
        raise exception 'no locations selected';
    end if;
    if v_n > v_max then
        raise exception '% locations selected; at most % per job', v_n, v_max;
    end if;
    insert into public.jobs (type, keyword_id, keyword_text, selection, estimate, locations_total)
    values (p_type, p_keyword_id, coalesce(p_keyword_text, ''), coalesce(p_selection, '{}'),
            coalesce(p_estimate, '{}'), v_n)
    returning id into v_id;
    insert into public.job_locations (job_id, location_id, overture_status, google_status)
    select v_id, v.location_id,
           case when p_type in ('overture', 'both') then 'pending' else 'skip' end,
           case when p_type in ('google', 'both') then 'pending' else 'skip' end
      from public.location_status v
     where (p_ids is not null and v.location_id = any (p_ids))
        or (p_ids is null
            and (p_country is null or v.country = p_country)
            and (p_state is null or v.state = p_state)
            and (p_search is null or v.city ilike '%' || p_search || '%' or v.postcode ilike p_search || '%')
            and (p_overture is null or v.overture_status = p_overture)
            and (p_google is null or v.google_status = p_google));
    return v_id;
end
$$;
revoke all on function public.engine_create_job(text, text, bigint, bigint[], text, text, text, text, text, jsonb, jsonb, integer) from public, anon;
grant execute on function public.engine_create_job(text, text, bigint, bigint[], text, text, text, text, text, jsonb, jsonb, integer) to authenticated;

-- 2. countries / states with counts (for the filter dropdowns)
create or replace function public.engine_location_groups()
returns table (country text, state text, locations integer)
language sql
stable
security invoker
set search_path = ''
as $$
    select l.country, l.state, count(*)::integer from public.locations l group by l.country, l.state order by 1, 2;
$$;
revoke all on function public.engine_location_groups() from public, anon;
grant execute on function public.engine_location_groups() to authenticated, service_role;

-- 3. estimate input, one row per country of the selection
create or replace function public.engine_estimate_input(
    p_ids bigint[] default null, p_country text default null, p_state text default null,
    p_search text default null, p_overture text default null, p_google text default null,
    p_margin double precision default 0.25)
returns table (
    country text, locations integer, overture_done integer, not_done integer, not_done_for_bbox integer,
    min_lat double precision, max_lat double precision, min_lng double precision, max_lng double precision,
    locations_in_bbox_not_done integer, avg_rows_per_done_location numeric)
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
    ), nd as (
        select * from sel where overture_release is null
    ), good as (
        select * from nd where coord_flag not like '%outside_state%' and coord_flag not like '%shared_point%'
    ), box as (
        -- flagged points are left out; when every not-done point of a country is flagged they are used anyway
        select c.country,
               coalesce(min(g.latitude), min(n.latitude)) as min_lat, coalesce(max(g.latitude), max(n.latitude)) as max_lat,
               coalesce(min(g.longitude), min(n.longitude)) as min_lng, coalesce(max(g.longitude), max(n.longitude)) as max_lng,
               count(distinct g.location_id)::integer as for_bbox
        from (select distinct sel.country from sel) c
        left join nd n on n.country = c.country
        left join good g on g.location_id = n.location_id
        group by c.country
    )
    select b.country,
           (select count(*) from sel s where s.country = b.country)::integer,
           (select count(*) from sel s where s.country = b.country and s.overture_release is not null)::integer,
           (select count(*) from nd s where s.country = b.country)::integer,
           b.for_bbox,
           b.min_lat, b.max_lat, b.min_lng, b.max_lng,
           (select count(*) from public.locations l
              left join public.location_stats ls on ls.location_id = l.id
             where l.country = b.country and ls.overture_release is null
               and l.latitude between b.min_lat - p_margin and b.max_lat + p_margin
               and l.longitude between b.min_lng - p_margin and b.max_lng + p_margin)::integer,
           (select round(avg(ls.overture_rows), 1) from public.location_stats ls
              join public.locations l on l.id = ls.location_id
             where l.country = b.country and ls.overture_release is not null and ls.overture_rows > 0)
    from box b
    order by b.country;
$$;
revoke all on function public.engine_estimate_input(bigint[], text, text, text, text, text, double precision) from public, anon;
grant execute on function public.engine_estimate_input(bigint[], text, text, text, text, text, double precision) to authenticated, service_role;

-- 4. database size in MB, admins only
create or replace function public.engine_db_size_mb()
returns numeric
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
    if not public.is_admin() then
        raise exception 'only admins can read the database size';
    end if;
    return round(pg_catalog.pg_database_size(pg_catalog.current_database()) / 1024.0 / 1024.0, 1);
end
$$;
revoke all on function public.engine_db_size_mb() from public, anon;
grant execute on function public.engine_db_size_mb() to authenticated;

commit;
