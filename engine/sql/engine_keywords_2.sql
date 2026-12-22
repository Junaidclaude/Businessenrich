-- =====================================================================================================
-- engine_keywords_2.sql - PLAN_V2 phase K2: jobs WITH a keyword (Google runs per location x keyword).
-- Run with: python engine/run_sql.py engine/sql/engine_keywords_2.sql --apply   (one transaction)
-- No table / column / row is dropped or deleted. Three FUNCTIONS get a new parameter (p_keyword_id); Postgres
-- cannot add a parameter in place, so the old versions are dropped and re-created right here (same transaction).
--
-- Hinglish:
--  1. engine_selected_locations(...): ek jagah selection ka rule. Keyword diya ho to "Google" filter us
--     keyword ka status dekhta hai (done / covered / not done ...), warna purana per-location status.
--  2. engine_keyword_id(text): keyword dhoondo ya banao (sirf admin; chhote akshar). Naya keyword ab Run panel
--     se type kar sakte ho.
--  3. engine_selection_summary / engine_estimate_input / engine_create_job: + p_keyword_id. Google / Both job
--     ke liye keyword zaroori. Jo location us keyword ke liye pehle se done / covered hai -> google_status
--     'already_done' (dobara nahi chalegi). engine_estimate_input ek naya column deta hai: google_todo.
--  4. location_keyword_status view: chal rahe job mein location ho to us keyword ke liye 'queued' / 'running'.
-- No keys, e-mails or URLs in this file.
-- =====================================================================================================

-- 0. index for "is this location in an active Google job?"
create index if not exists job_locations_google_open on public.job_locations (location_id)
    where google_status in ('pending', 'running');

-- 1. one selection rule for all functions ------------------------------------------------------------------
create or replace function public.engine_selected_locations(
    p_ids bigint[] default null, p_country text default null, p_state text default null,
    p_search text default null, p_overture text default null, p_google text default null,
    p_keyword_id bigint default null)
returns table (location_id bigint, country text, state text, latitude double precision, longitude double precision,
               coord_flag text, overture_release text, overture_rows integer, google_status text)
language sql
stable
security invoker
set search_path = ''
as $$
    select v.location_id, v.country, v.state, v.latitude, v.longitude, v.coord_flag, v.overture_release,
           v.overture_rows,
           case when p_keyword_id is null then v.google_status else coalesce(kv.google_status, 'not done') end
    from public.location_status v
    left join public.location_keyword_status kv
           on p_keyword_id is not null and kv.keyword_id = p_keyword_id and kv.location_id = v.location_id
    where (p_ids is not null and v.location_id = any (p_ids))
       or (p_ids is null
           and (p_country is null or v.country = p_country)
           and (p_state is null or v.state = p_state)
           and (p_search is null or v.city ilike '%' || p_search || '%' or v.postcode ilike p_search || '%')
           and (p_overture is null or v.overture_status = p_overture)
           and (p_google is null or
                (case when p_keyword_id is null then v.google_status
                      else coalesce(kv.google_status, 'not done') end) = p_google));
$$;
revoke all on function public.engine_selected_locations(bigint[], text, text, text, text, text, bigint) from public, anon;
grant execute on function public.engine_selected_locations(bigint[], text, text, text, text, text, bigint) to authenticated, service_role;

-- 2. find or create a keyword (admins only) ---------------------------------------------------------------
create or replace function public.engine_keyword_id(p_text text)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_text text := lower(btrim(regexp_replace(coalesce(p_text, ''), '\s+', ' ', 'g')));
    v_id bigint;
begin
    if not public.is_admin() then
        raise exception 'only admins can add keywords';
    end if;
    if v_text = '' or length(v_text) > 80 then
        raise exception 'keyword must be 1-80 characters';
    end if;
    select k.id into v_id from public.keywords k where k.kind = 'KEYWORD' and k.text = v_text order by k.id limit 1;
    if v_id is null then
        insert into public.keyword_types (code, name, position) values ('KEYWORD', 'Keyword', 0)
            on conflict (code) do nothing;
        insert into public.keywords (text, kind) values (v_text, 'KEYWORD') returning id into v_id;
    end if;
    return v_id;
end
$$;
revoke all on function public.engine_keyword_id(text) from public, anon;
grant execute on function public.engine_keyword_id(text) to authenticated, service_role;

-- 3a. selection summary (+ keyword) ------------------------------------------------------------------------
drop function if exists public.engine_selection_summary(bigint[], text, text, text, text, text);
create or replace function public.engine_selection_summary(
    p_ids bigint[] default null, p_country text default null, p_state text default null,
    p_search text default null, p_overture text default null, p_google text default null,
    p_keyword_id bigint default null)
returns table (
    locations integer, locations_for_bbox integer, overture_done integer, overture_rows_known bigint,
    min_lat double precision, max_lat double precision, min_lng double precision, max_lng double precision,
    countries text[], google_todo integer)
language sql
stable
security invoker
set search_path = ''
as $$
    with sel as (
        select * from public.engine_selected_locations(p_ids, p_country, p_state, p_search, p_overture, p_google, p_keyword_id)
    ), good as (
        select * from sel where coord_flag not like '%outside_state%' and coord_flag not like '%shared_point%'
    )
    select (select count(*) from sel)::integer,
           (select count(*) from good)::integer,
           (select count(*) from sel where overture_release is not null)::integer,
           (select coalesce(sum(overture_rows), 0) from sel)::bigint,
           (select min(latitude) from good), (select max(latitude) from good),
           (select min(longitude) from good), (select max(longitude) from good),
           (select coalesce(array_agg(distinct country), '{}') from sel),
           (select count(*) from sel where google_status not in ('done', 'covered'))::integer;
$$;
revoke all on function public.engine_selection_summary(bigint[], text, text, text, text, text, bigint) from public, anon;
grant execute on function public.engine_selection_summary(bigint[], text, text, text, text, text, bigint) to authenticated, service_role;

-- 3b. estimate input (+ keyword, + google_todo per country) --------------------------------------------------
drop function if exists public.engine_estimate_input(bigint[], text, text, text, text, text, double precision);
create or replace function public.engine_estimate_input(
    p_ids bigint[] default null, p_country text default null, p_state text default null,
    p_search text default null, p_overture text default null, p_google text default null,
    p_margin double precision default 0.25, p_keyword_id bigint default null)
returns table (
    country text, locations integer, overture_done integer, not_done integer, not_done_for_bbox integer,
    min_lat double precision, max_lat double precision, min_lng double precision, max_lng double precision,
    locations_in_bbox_not_done integer, avg_rows_per_done_location numeric, google_todo integer)
language sql
stable
security invoker
set search_path = ''
as $$
    with sel as (
        select * from public.engine_selected_locations(p_ids, p_country, p_state, p_search, p_overture, p_google, p_keyword_id)
    ), nd as (
        select * from sel where overture_release is null
    ), good as (
        select * from nd where coord_flag not like '%outside_state%' and coord_flag not like '%shared_point%'
    ), box as (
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
             where l.country = b.country and ls.overture_release is not null and ls.overture_rows > 0),
           (select count(*) from sel s where s.country = b.country and s.google_status not in ('done', 'covered'))::integer
    from box b
    order by b.country;
$$;
revoke all on function public.engine_estimate_input(bigint[], text, text, text, text, text, double precision, bigint) from public, anon;
grant execute on function public.engine_estimate_input(bigint[], text, text, text, text, text, double precision, bigint) to authenticated, service_role;

-- 3c. create job (+ keyword; Google needs one; done / covered locations -> already_done) ----------------------
drop function if exists public.engine_create_job(text, text, bigint, bigint[], text, text, text, text, text, jsonb, jsonb, integer);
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
    v_kw bigint := p_keyword_id;
    v_kw_text text := '';
    v_max integer := least(coalesce(p_max, 20000), 20000);
begin
    if not public.is_admin() then
        raise exception 'only admins can create jobs';
    end if;
    if p_type is null or p_type not in ('overture', 'google', 'both') then
        raise exception 'unknown job type: %', p_type;
    end if;
    if v_kw is null and coalesce(btrim(p_keyword_text), '') <> '' then
        v_kw := public.engine_keyword_id(p_keyword_text);
    end if;
    if p_type in ('google', 'both') and v_kw is null then
        raise exception 'a Google job needs a keyword';
    end if;
    if v_kw is not null then
        select k.text into v_kw_text from public.keywords k where k.id = v_kw;
        if v_kw_text is null then
            raise exception 'keyword % not found', v_kw;
        end if;
    end if;
    select count(*) into v_n
      from public.engine_selected_locations(p_ids, p_country, p_state, p_search, p_overture, p_google, v_kw);
    if v_n = 0 then
        raise exception 'no locations selected';
    end if;
    if v_n > v_max then
        raise exception '% locations selected; at most % per job', v_n, v_max;
    end if;
    insert into public.jobs (type, keyword_id, keyword_text, selection, estimate, locations_total)
    values (p_type, v_kw, coalesce(v_kw_text, ''), coalesce(p_selection, '{}'), coalesce(p_estimate, '{}'), v_n)
    returning id into v_id;
    insert into public.job_locations (job_id, location_id, overture_status, google_status)
    select v_id, s.location_id,
           case when p_type in ('overture', 'both') then 'pending' else 'skip' end,
           case when p_type not in ('google', 'both') then 'skip'
                when s.google_status in ('done', 'covered') then 'already_done'
                else 'pending' end
      from public.engine_selected_locations(p_ids, p_country, p_state, p_search, p_overture, p_google, v_kw) s;
    return v_id;
end
$$;
revoke all on function public.engine_create_job(text, text, bigint, bigint[], text, text, text, text, text, jsonb, jsonb, integer) from public, anon;
grant execute on function public.engine_create_job(text, text, bigint, bigint[], text, text, text, text, text, jsonb, jsonb, integer) to authenticated;

-- 4. status view: an active Google job of this keyword shows queued / running ---------------------------------
create or replace view public.location_keyword_status with (security_invoker = true) as
select l.id as location_id, l.country, l.state, l.city, l.postcode, l.district, l.latitude, l.longitude,
       l.coord_flag,
       coalesce(nullif(s.overture_active, ''),
                case when s.overture_release is not null then 'done' else 'not done' end) as overture_status,
       s.overture_release,
       coalesce(s.overture_rows, 0) as overture_rows,
       k.id   as keyword_id,
       k.text as keyword,
       case when aj.google_status = 'running' then 'running'
            when aj.google_status = 'pending' then 'queued'
            else case t.status when 'waiting' then 'queued' when 'collecting' then 'running'
                               when 'done' then 'done' when 'covered' then 'covered' when 'failed' then 'failed'
                               else 'not done' end
       end as google_status,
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
       greatest(s.updated_at, ks.updated_at, t.updated_at) as stats_updated_at,
       aj.job_id as google_job_id
from public.locations l
cross join public.keywords k
left join public.location_stats s on s.location_id = l.id
left join public.tasks t on t.keyword_id = k.id and t.location_id = l.id
left join public.tasks cb on cb.id = t.covered_by_id
left join public.locations cl on cl.id = cb.location_id
left join public.keyword_location_stats ks on ks.keyword_id = k.id and ks.location_id = l.id
left join lateral (
    select jl.google_status, jl.job_id
    from public.job_locations jl
    join public.jobs j on j.id = jl.job_id
    where jl.location_id = l.id and j.keyword_id = k.id
      and jl.google_status in ('pending', 'running') and j.status in ('queued', 'running', 'paused')
    order by (jl.google_status = 'running') desc, jl.job_id desc
    limit 1
) aj on true
where k.kind = 'KEYWORD';

revoke all on public.location_keyword_status from anon;
grant select on public.location_keyword_status to authenticated;

notify pgrst, 'reload schema';
