-- =====================================================================================================
-- collect_1.sql - PLAN_COLLECT (engine/PLAN_COLLECT.md): keyword x place "Collect" page, step 1 = database.
-- NOT run by Claude. Show:  python engine/run_sql.py engine/sql/collect_1.sql
--                    Run:   python engine/run_sql.py engine/sql/collect_1.sql --apply   (or paste in the SQL editor)
-- One transaction (error = nothing changes). Safe to run twice. No DROP TABLE / DELETE / TRUNCATE.
--
-- Hinglish:
--  * Google ka ek hi sach: tasks (keyword x location). Isme do naye status: 'blocked', 'paused'.
--  * Keyword tree NAYE rows nahi banata: view collect_keyword_tree har keyword ko uski final category se
--    Category > Subcategory > keyword me rakhta hai (Google: subcategory > specific category; Overture: hierarchy
--    level 1 > level 2; bina category wale keywords: "Own keywords"). Paused = keywords.is_active = false.
--  * Page par recount NAHI hota: collect_summary (keyword x state ke counts) + collect_place_counts (state ke
--    locations + Overture done / flagged). collect_refresh() inhe dobara ginta hai: job ke baad (worker, step 2) aur
--    Refresh button se. Postcode/suburb level par hi live count (sirf us state ke rows, lazy).
--  * Overture rule (ek jagah): overture_status_of(): outside_state / shared_point point + 0 rows = 'flagged', 'done' nahi.
--  * Selection (radio + ticks) collect_selection me save hoti hai (1 row).
--
-- Contents
--   1. tasks: status may also be 'blocked' / 'paused' (CHECK rule re-created one value wider) + 1 index
--   2. overture_status_of()              the ONE Overture status rule
--   3. view collect_keyword_tree         keyword -> category / subcategory (from final_categories)
--   4. tables collect_summary, collect_place_counts + collect_refresh()
--   5. read functions: collect_selected_keywords, collect_place_scope, collect_kw_counts, collect_keyword_nodes,
--      collect_places, collect_overture, collect_footer
--   6. collect_selection (saved ticks + radio) and collect_set_keywords() (admin: priority / pause)
--   7. rights + first fill (select collect_refresh())
-- No keys, e-mails or URLs in this file.
-- =====================================================================================================

begin;

-- 1. tasks status + index ---------------------------------------------------------------------------------------
-- A CHECK rule cannot be widened in place: it is dropped and re-created WIDER in the same transaction (all old values
-- stay allowed). If the live rule has another name, the check block below stops the whole file.
alter table public.tasks drop constraint if exists tasks_status_check;
alter table public.tasks add constraint tasks_status_check
    check (status in ('waiting', 'collecting', 'done', 'covered', 'failed', 'blocked', 'paused'));
do $$
declare v text;
begin
    select string_agg(conname, ', ') into v from pg_catalog.pg_constraint
     where conrelid = 'public.tasks'::regclass and contype = 'c' and conname <> 'tasks_status_check'
       and pg_catalog.pg_get_constraintdef(oid) like '%status%';
    if v is not null then
        raise exception 'collect_1: tasks has another status rule (%): nothing was changed, tell Claude', v;
    end if;
end
$$;
create index if not exists tasks_location_status on public.tasks (location_id, status);

-- 2. the Overture status rule (used by collect_* and, after collect_2_overture_flag.sql, by the old views) ------
create or replace function public.overture_status_of(p_release text, p_active text, p_coord_flag text, p_rows integer)
returns text
language sql
immutable
set search_path = ''
as $$
    select case
        when coalesce(p_active, '') <> '' then p_active                       -- queued / running
        when p_release is null then 'not done'
        when coalesce(p_rows, 0) = 0
             and (coalesce(p_coord_flag, '') like '%outside_state%' or coalesce(p_coord_flag, '') like '%shared_point%')
            then 'flagged'                                                      -- point is a placeholder: proves nothing
        else 'done'
    end;
$$;

-- 3. keyword tree (derived, no new rows) --------------------------------------------------------------------------
create or replace view public.collect_keyword_tree with (security_invoker = true) as
with k as (
    select k.id as keyword_id, k.text as keyword, k.priority, k.is_active, k.final_category_id,
           f.origin, f.google_level, f.name as fc_name, nullif(f.google_subcategory, '') as g_sub,
           string_to_array(nullif(f.overture_hierarchy, ''), ' > ') as oh
    from public.keywords k
    left join public.final_categories f on f.final_id = k.final_category_id
    where k.kind = 'KEYWORD'
)
select keyword_id, keyword, priority, is_active, final_category_id,
       case when origin = 'google_base' then 'google' when origin is not null and oh is not null then 'overture'
            else 'own' end as source,
       case when origin = 'google_base' and google_level = 'specific' and g_sub is not null then 'g:' || g_sub
            when origin = 'google_base' then 'g:' || fc_name
            when origin is not null and oh is not null then 'o:' || oh[1]
            else 'own' end as cat_key,
       case when origin = 'google_base' and google_level = 'specific' and g_sub is not null then g_sub
            when origin = 'google_base' then fc_name
            when origin is not null and oh is not null then initcap(replace(oh[1], '_', ' '))
            else 'Own keywords' end as cat_name,
       case when origin = 'google_base' and google_level = 'specific' and g_sub is not null then final_category_id
            when origin is not null and origin <> 'google_base' and cardinality(oh) >= 3 then 'o:' || oh[1] || ' > ' || oh[2]
            end as sub_key,
       case when origin = 'google_base' and google_level = 'specific' and g_sub is not null then fc_name
            when origin is not null and origin <> 'google_base' and cardinality(oh) >= 3 then initcap(replace(oh[2], '_', ' '))
            end as sub_name
from k;

-- 4. summary tables + refresh ---------------------------------------------------------------------------------------
create table if not exists public.collect_summary (
    keyword_id  bigint not null references public.keywords (id) on delete cascade,
    country     text not null,
    state       text not null,
    done        integer not null default 0,
    covered     integer not null default 0,
    failed      integer not null default 0,
    blocked     integer not null default 0,
    paused      integer not null default 0,
    waiting     integer not null default 0,
    collecting  integer not null default 0,
    updated_at  timestamptz not null default now(),
    primary key (keyword_id, country, state)
);
create index if not exists collect_summary_place on public.collect_summary (country, state);

create table if not exists public.collect_place_counts (
    country           text not null,
    state             text not null,
    locations         integer not null default 0,
    overture_done     integer not null default 0,
    overture_flagged  integer not null default 0,
    overture_active   integer not null default 0,
    overture_rows     bigint  not null default 0,
    updated_at        timestamptz not null default now(),
    primary key (country, state)
);

-- who may refresh: an admin login, the engine (service role), or a direct database connection (SQL editor / run_sql)
create or replace function public.collect_may_write()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select nullif(current_setting('request.jwt.claims', true), '') is null
        or coalesce(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role', '') = 'service_role'
        or public.is_admin();
$$;

create or replace function public.collect_refresh()
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare v_up integer; v_zero integer; v_pl integer; v_t0 timestamptz := clock_timestamp();
begin
    if not public.collect_may_write() then raise exception 'only admins or the engine can refresh the counts'; end if;
    perform pg_catalog.pg_advisory_xact_lock(4242001);                -- one refresh at a time

    -- one statement: count tasks per keyword x state, write only changed rows, set rows whose tasks are gone to 0
    -- (rows are never removed)
    with agg as (
        select t.keyword_id, l.country, l.state,
               count(*) filter (where t.status = 'done')::integer       as done,
               count(*) filter (where t.status = 'covered')::integer    as covered,
               count(*) filter (where t.status = 'failed')::integer     as failed,
               count(*) filter (where t.status = 'blocked')::integer    as blocked,
               count(*) filter (where t.status = 'paused')::integer     as paused,
               count(*) filter (where t.status = 'waiting')::integer    as waiting,
               count(*) filter (where t.status = 'collecting')::integer as collecting
        from public.tasks t join public.locations l on l.id = t.location_id
        group by t.keyword_id, l.country, l.state
    ), up as (
        insert into public.collect_summary as s (keyword_id, country, state, done, covered, failed, blocked, paused,
                                                 waiting, collecting, updated_at)
        select a.keyword_id, a.country, a.state, a.done, a.covered, a.failed, a.blocked, a.paused, a.waiting,
               a.collecting, now() from agg a
        on conflict (keyword_id, country, state) do update set
            done = excluded.done, covered = excluded.covered, failed = excluded.failed, blocked = excluded.blocked,
            paused = excluded.paused, waiting = excluded.waiting, collecting = excluded.collecting, updated_at = now()
        where (s.done, s.covered, s.failed, s.blocked, s.paused, s.waiting, s.collecting)
              is distinct from (excluded.done, excluded.covered, excluded.failed, excluded.blocked, excluded.paused,
                                excluded.waiting, excluded.collecting)
        returning 1
    ), zero as (
        update public.collect_summary s
           set done = 0, covered = 0, failed = 0, blocked = 0, paused = 0, waiting = 0, collecting = 0, updated_at = now()
         where (s.done + s.covered + s.failed + s.blocked + s.paused + s.waiting + s.collecting) > 0
           and not exists (select 1 from agg a where a.keyword_id = s.keyword_id and a.country = s.country and a.state = s.state)
        returning 1
    )
    select (select count(*) from up), (select count(*) from zero) into v_up, v_zero;

    insert into public.collect_place_counts as p (country, state, locations, overture_done, overture_flagged,
                                                  overture_active, overture_rows, updated_at)
    select l.country, l.state, count(*)::integer,
           count(*) filter (where public.overture_status_of(s.overture_release, s.overture_active, l.coord_flag, s.overture_rows) = 'done')::integer,
           count(*) filter (where public.overture_status_of(s.overture_release, s.overture_active, l.coord_flag, s.overture_rows) = 'flagged')::integer,
           count(*) filter (where coalesce(s.overture_active, '') <> '')::integer,
           coalesce(sum(s.overture_rows), 0)::bigint, now()
    from public.locations l left join public.location_stats s on s.location_id = l.id
    group by l.country, l.state
    on conflict (country, state) do update set
        locations = excluded.locations, overture_done = excluded.overture_done, overture_flagged = excluded.overture_flagged,
        overture_active = excluded.overture_active, overture_rows = excluded.overture_rows, updated_at = now();
    get diagnostics v_pl = row_count;

    return jsonb_build_object('summary_rows_changed', v_up, 'summary_rows_zeroed', v_zero, 'places', v_pl,
                              'seconds', round(extract(epoch from clock_timestamp() - v_t0)::numeric, 2));
end
$$;

-- 5. read functions (SECURITY INVOKER: they read with the caller's own rights) -----------------------------------
-- keyword selection -> active leaf keywords. Nothing ticked = all active keywords. Paused leaves are never selected.
create or replace function public.collect_selected_keywords(
    p_cats text[] default null, p_subs text[] default null, p_ids bigint[] default null)
returns table (keyword_id bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    select t.keyword_id from public.collect_keyword_tree t
    where t.is_active
      and (  coalesce(cardinality(p_cats), 0) + coalesce(cardinality(p_subs), 0) + coalesce(cardinality(p_ids), 0) = 0
          or t.cat_key = any (p_cats) or t.sub_key = any (p_subs) or t.keyword_id = any (p_ids));
$$;

-- place selection: p_states = 'AU' (whole country) or 'AU|NSW'; p_loc_ids = single suburbs / postcodes.
-- Nothing ticked = all places. Returns the states that are fully picked + picked locations outside them.
create or replace function public.collect_place_scope(p_states text[] default null, p_loc_ids bigint[] default null)
returns table (all_places boolean, full_states text[], extra_loc_ids bigint[], n_locations bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    with s as (select coalesce(p_states, '{}') as st, coalesce(p_loc_ids, '{}') as li),
    fs as (select pc.country || '|' || pc.state as k, pc.locations
           from public.collect_place_counts pc, s
           where pc.country || '|' || pc.state = any (s.st) or pc.country = any (s.st)),
    xl as (select l.id from public.locations l, s
           where l.id = any (s.li) and (l.country || '|' || l.state) not in (select k from fs))
    select cardinality(s.st) + cardinality(s.li) = 0,
           coalesce((select array_agg(k) from fs), '{}'),
           coalesce((select array_agg(id) from xl), '{}'),
           case when cardinality(s.st) + cardinality(s.li) = 0
                then (select coalesce(sum(locations), 0) from public.collect_place_counts)
                else (select coalesce(sum(locations), 0) from fs) + (select count(*) from xl) end::bigint
    from s;
$$;

-- task counts per keyword inside a place selection (summary for whole states, live tasks for single locations)
create or replace function public.collect_kw_counts(p_states text[] default null, p_loc_ids bigint[] default null)
returns table (keyword_id bigint, done bigint, covered bigint, failed bigint, blocked bigint, paused bigint,
               waiting bigint, collecting bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    with sc as (select * from public.collect_place_scope(p_states, p_loc_ids))
    select x.keyword_id, sum(x.done), sum(x.covered), sum(x.failed), sum(x.blocked), sum(x.paused),
           sum(x.waiting), sum(x.collecting)
    from (
        select cs.keyword_id, cs.done, cs.covered, cs.failed, cs.blocked, cs.paused, cs.waiting, cs.collecting
        from public.collect_summary cs, sc
        where sc.all_places or (cs.country || '|' || cs.state) = any (sc.full_states)
        union all
        select t.keyword_id, (t.status = 'done')::int, (t.status = 'covered')::int, (t.status = 'failed')::int,
               (t.status = 'blocked')::int, (t.status = 'paused')::int, (t.status = 'waiting')::int,
               (t.status = 'collecting')::int
        from public.tasks t, sc
        where t.location_id = any (sc.extra_loc_ids)
    ) x
    group by x.keyword_id;
$$;

-- keyword tree, one level at a time (lazy): p_level 'cat' (top), 'sub' (children of p_parent = cat_key),
-- 'kw' (keywords of p_parent = sub_key). Done % = done / (leaves x places); covered shown separately.
create or replace function public.collect_keyword_nodes(
    p_level text default 'cat', p_parent text default null,
    p_states text[] default null, p_loc_ids bigint[] default null)
returns table (node_key text, label text, node_kind text, source text, priority smallint, paused boolean,
               leaves bigint, active_leaves bigint, places bigint, pairs bigint, done bigint, covered bigint,
               failed bigint, blocked bigint, todo bigint, done_pct numeric, covered_pct numeric, has_children boolean)
language sql
stable
security invoker
set search_path = ''
as $$
    with sc as (select n_locations as n from public.collect_place_scope(p_states, p_loc_ids)),
    c as (select * from public.collect_kw_counts(p_states, p_loc_ids)),
    t as (
        select tr.*, coalesce(c.done, 0) as d, coalesce(c.covered, 0) as cv, coalesce(c.failed, 0) as f,
               coalesce(c.blocked, 0) as b, coalesce(c.paused, 0) as ps,
               case p_level when 'cat' then tr.cat_key
                            when 'sub' then coalesce(tr.sub_key, 'kw:' || tr.keyword_id)
                            else 'kw:' || tr.keyword_id end as nk,
               case p_level when 'cat' then tr.cat_name
                            when 'sub' then coalesce(tr.sub_name, tr.keyword)
                            else tr.keyword end as lb,
               case when p_level = 'cat' then 'category'
                    when p_level = 'sub' and tr.sub_key is not null then 'subcategory'
                    else 'keyword' end as kind
        from public.collect_keyword_tree tr
        left join c on c.keyword_id = tr.keyword_id
        where p_level = 'cat'
           or (p_level = 'sub' and tr.cat_key = p_parent)
           or (p_level = 'kw' and tr.sub_key = p_parent)
    )
    select t.nk, min(t.lb), min(t.kind), min(t.source),
           case when min(t.kind) = 'keyword' then min(t.priority) end,
           bool_and(not t.is_active),
           count(*), count(*) filter (where t.is_active), sc.n,
           count(*) * sc.n,
           sum(t.d)::bigint, sum(t.cv)::bigint, sum(t.f)::bigint, sum(t.b)::bigint,
           greatest(0, count(*) filter (where t.is_active) * sc.n
                       - coalesce(sum(t.d + t.cv + t.ps) filter (where t.is_active), 0))::bigint,
           round(100.0 * sum(t.d) / nullif(count(*) * sc.n, 0), 2),
           round(100.0 * sum(t.cv) / nullif(count(*) * sc.n, 0), 2),
           min(t.kind) <> 'keyword'
    from t, sc
    group by t.nk, sc.n
    order by min(t.lb);
$$;

-- places tree, one level at a time (lazy): no country -> countries; country -> states; country + state -> suburbs /
-- postcodes (paged, live counts). p_search (any level) -> matching suburbs / postcodes. "To do" = open searches of the
-- selected keywords = keywords x locations - done - covered - paused.
create or replace function public.collect_places(
    p_country text default null, p_state text default null, p_search text default null,
    p_cats text[] default null, p_subs text[] default null, p_ids bigint[] default null,
    p_limit integer default 200, p_offset integer default 0)
returns table (node_key text, label text, level text, locations bigint, keywords bigint, pairs bigint,
               done bigint, covered bigint, failed bigint, blocked bigint, todo bigint,
               overture_done bigint, overture_flagged bigint, overture_status text, has_children boolean)
language plpgsql
stable
security invoker
set search_path = ''
as $$
declare v_q text := nullif(btrim(coalesce(p_search, '')), '');
begin
    if v_q is not null or (p_country is not null and p_state is not null) then
        return query
        with _ck as (select s.keyword_id from public.collect_selected_keywords(p_cats, p_subs, p_ids) s),
        l as (
            select l.id, l.country, l.state, l.city, l.postcode, l.coord_flag from public.locations l
            where (v_q is null and l.country = p_country and l.state = p_state)
               or (v_q is not null and (p_country is null or l.country = p_country) and (p_state is null or l.state = p_state)
                   and (l.postcode ilike v_q || '%' or l.city ilike '%' || v_q || '%'))
            order by l.postcode, l.city, l.id
            limit greatest(1, least(p_limit, 1000)) offset greatest(0, p_offset)
        ), tc as (
            select t.location_id,
                   count(*) filter (where t.status = 'done') as d, count(*) filter (where t.status = 'covered') as cv,
                   count(*) filter (where t.status = 'failed') as f, count(*) filter (where t.status = 'blocked') as b,
                   count(*) filter (where t.status = 'paused') as ps
            from public.tasks t join _ck k on k.keyword_id = t.keyword_id
            where t.location_id in (select id from l)
            group by t.location_id
        ), nk as (select count(*) as n from _ck)
        select 'loc:' || l.id, l.postcode || ' ' || l.city || case when v_q is not null then ' (' || l.state || ')' else '' end,
               'location', 1::bigint, nk.n, nk.n,
               coalesce(tc.d, 0), coalesce(tc.cv, 0), coalesce(tc.f, 0), coalesce(tc.b, 0),
               greatest(0, nk.n - coalesce(tc.d, 0) - coalesce(tc.cv, 0) - coalesce(tc.ps, 0)),
               (public.overture_status_of(s.overture_release, s.overture_active, l.coord_flag, s.overture_rows) = 'done')::int::bigint,
               (public.overture_status_of(s.overture_release, s.overture_active, l.coord_flag, s.overture_rows) = 'flagged')::int::bigint,
               public.overture_status_of(s.overture_release, s.overture_active, l.coord_flag, s.overture_rows),
               false
        from l cross join nk
        left join tc on tc.location_id = l.id
        left join public.location_stats s on s.location_id = l.id
        order by l.postcode, l.city;
        return;
    end if;

    return query
    with _ck as (select s.keyword_id from public.collect_selected_keywords(p_cats, p_subs, p_ids) s),
    pc as (
        select case when p_country is null then p.country else p.country || '|' || p.state end as k,
               case when p_country is null then p.country else p.state end as lb,
               sum(p.locations)::bigint as locs, sum(p.overture_done)::bigint as od, sum(p.overture_flagged)::bigint as ofl
        from public.collect_place_counts p
        where p_country is null or p.country = p_country
        group by 1, 2
    ), sm as (
        select case when p_country is null then cs.country else cs.country || '|' || cs.state end as k,
               sum(cs.done)::bigint as d, sum(cs.covered)::bigint as cv, sum(cs.failed)::bigint as f,
               sum(cs.blocked)::bigint as b, sum(cs.paused)::bigint as ps
        from public.collect_summary cs join _ck k on k.keyword_id = cs.keyword_id
        where p_country is null or cs.country = p_country
        group by 1
    ), nk as (select count(*) as n from _ck)
    select pc.k, pc.lb, case when p_country is null then 'country' else 'state' end, pc.locs, nk.n, pc.locs * nk.n,
           coalesce(sm.d, 0), coalesce(sm.cv, 0), coalesce(sm.f, 0), coalesce(sm.b, 0),
           greatest(0, pc.locs * nk.n - coalesce(sm.d, 0) - coalesce(sm.cv, 0) - coalesce(sm.ps, 0)),
           pc.od, pc.ofl, null::text, true
    from pc cross join nk
    left join sm on sm.k = pc.k
    order by pc.lb;
end
$$;

-- Overture for ONE keyword: per country / state / location, locations done (rule above), flagged, all Overture rows,
-- and rows that match the keyword (keyword_location_stats.overture_rows, written by engine_tag_overture).
-- keyword_tagged = false -> the keyword was never tagged: its match count is unknown, not 0.
create or replace function public.collect_overture(p_keyword_id bigint, p_country text default null, p_state text default null)
returns table (node_key text, label text, locations bigint, overture_done bigint, overture_flagged bigint,
               overture_rows bigint, keyword_rows bigint, keyword_tagged boolean)
language sql
stable
security invoker
set search_path = ''
as $$
    with tg as (select exists (select 1 from public.business_keywords bk
                               where bk.keyword_id = p_keyword_id and bk.match_via in ('overture_category', 'overture_name')) as t),
    l as (
        select case when p_country is null then l.country
                    when p_state is null then l.country || '|' || l.state
                    else 'loc:' || l.id end as k,
               case when p_country is null then l.country
                    when p_state is null then l.state
                    else l.postcode || ' ' || l.city end as lb,
               public.overture_status_of(s.overture_release, s.overture_active, l.coord_flag, s.overture_rows) as os,
               coalesce(s.overture_rows, 0) as r, coalesce(ks.overture_rows, 0) as kr
        from public.locations l
        left join public.location_stats s on s.location_id = l.id
        left join public.keyword_location_stats ks on ks.location_id = l.id and ks.keyword_id = p_keyword_id
        where (p_country is null or l.country = p_country) and (p_state is null or l.state = p_state)
    )
    select l.k, min(l.lb), count(*), count(*) filter (where l.os = 'done'), count(*) filter (where l.os = 'flagged'),
           sum(l.r)::bigint, sum(l.kr)::bigint, tg.t
    from l, tg
    group by l.k, tg.t
    order by min(l.lb);
$$;

-- footer: searches to do for the whole selection, collectors collecting now, engine online, when counts were made
create or replace function public.collect_footer(
    p_cats text[] default null, p_subs text[] default null, p_ids bigint[] default null,
    p_states text[] default null, p_loc_ids bigint[] default null)
returns jsonb
language sql
stable
security invoker
set search_path = ''
as $$
    with k as (select keyword_id from public.collect_selected_keywords(p_cats, p_subs, p_ids)),
    sc as (select n_locations as n from public.collect_place_scope(p_states, p_loc_ids)),
    c as (select coalesce(sum(x.done + x.covered + x.paused), 0) as closed
          from public.collect_kw_counts(p_states, p_loc_ids) x join k on k.keyword_id = x.keyword_id)
    select jsonb_build_object(
        'keywords', (select count(*) from k),
        'places', (select n from sc),
        'searches_to_do', greatest(0, (select count(*) from k) * (select n from sc) - (select closed from c)),
        'collectors_collecting', (select count(*) from public.collectors co
                                  where co.state = 'collecting' and co.revoked_at is null
                                    and co.last_seen_at > now() - interval '2 minutes'),
        'engine_online', exists (select 1 from public.engine_heartbeat h where h.last_seen > now() - interval '60 seconds'),
        'engine_state', (select h.state from public.engine_heartbeat h order by h.last_seen desc limit 1),
        'counts_updated_at', (select max(updated_at) from public.collect_place_counts));
$$;

-- 6. saved selection + keyword priority / pause ---------------------------------------------------------------------
create table if not exists public.collect_selection (
    id          smallint primary key default 1 check (id = 1),
    mode        text not null default 'priority' check (mode in ('priority', 'picked')),   -- Most important first / Only what I pick
    kw_cats     text[] not null default '{}',
    kw_subs     text[] not null default '{}',
    kw_ids      bigint[] not null default '{}',
    states      text[] not null default '{}',
    loc_ids     bigint[] not null default '{}',
    updated_by  uuid references auth.users (id) on delete set null default auth.uid(),
    updated_at  timestamptz not null default now()
);
insert into public.collect_selection (id) values (1) on conflict (id) do nothing;

-- admin: set priority (1 low / 2 normal / 3 high) and / or pause (true) / resume (false) every keyword under the ticks
create or replace function public.collect_set_keywords(
    p_cats text[] default null, p_subs text[] default null, p_ids bigint[] default null,
    p_priority smallint default null, p_paused boolean default null)
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare v integer;
begin
    if not public.is_admin() then raise exception 'only admins can change keywords'; end if;
    if p_priority is not null and p_priority not in (1, 2, 3) then raise exception 'priority must be 1, 2 or 3'; end if;
    if coalesce(cardinality(p_cats), 0) + coalesce(cardinality(p_subs), 0) + coalesce(cardinality(p_ids), 0) = 0 then
        raise exception 'tick at least one keyword, subcategory or category';
    end if;
    update public.keywords k
       set priority = coalesce(p_priority, k.priority),
           is_active = case when p_paused is null then k.is_active else not p_paused end
     where k.id in (select t.keyword_id from public.collect_keyword_tree t
                    where t.cat_key = any (p_cats) or t.sub_key = any (p_subs) or t.keyword_id = any (p_ids))
       and (k.priority is distinct from coalesce(p_priority, k.priority)
            or k.is_active is distinct from (case when p_paused is null then k.is_active else not p_paused end));
    get diagnostics v = row_count;
    return v;
end
$$;

-- 7. rights ----------------------------------------------------------------------------------------------------------
-- new tables: admins read (the Collect page is an admin page); writes only via collect_refresh / the admin policy below
do $$
declare t text;
begin
    foreach t in array array['collect_summary', 'collect_place_counts', 'collect_selection'] loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on table public.%I from anon', t);
        execute format('revoke insert, update, delete, truncate on table public.%I from authenticated', t);
        execute format('grant select on table public.%I to authenticated', t);
        execute format('drop policy if exists %I on public.%I', t || '_admin_read', t);
        execute format('create policy %I on public.%I for select to authenticated using ((select public.is_admin()))',
                       t || '_admin_read', t);
    end loop;
end
$$;
grant update (mode, kw_cats, kw_subs, kw_ids, states, loc_ids, updated_by, updated_at) on public.collect_selection to authenticated;
drop policy if exists collect_selection_admin_update on public.collect_selection;
create policy collect_selection_admin_update on public.collect_selection for update to authenticated
    using ((select public.is_admin())) with check ((select public.is_admin()));

revoke all on public.collect_keyword_tree from anon;
grant select on public.collect_keyword_tree to authenticated;

revoke all on function public.overture_status_of(text, text, text, integer) from public, anon;
revoke all on function public.collect_may_write() from public, anon;
revoke all on function public.collect_refresh() from public, anon;
revoke all on function public.collect_selected_keywords(text[], text[], bigint[]) from public, anon;
revoke all on function public.collect_place_scope(text[], bigint[]) from public, anon;
revoke all on function public.collect_kw_counts(text[], bigint[]) from public, anon;
revoke all on function public.collect_keyword_nodes(text, text, text[], bigint[]) from public, anon;
revoke all on function public.collect_places(text, text, text, text[], text[], bigint[], integer, integer) from public, anon;
revoke all on function public.collect_overture(bigint, text, text) from public, anon;
revoke all on function public.collect_footer(text[], text[], bigint[], text[], bigint[]) from public, anon;
revoke all on function public.collect_set_keywords(text[], text[], bigint[], smallint, boolean) from public, anon;
grant execute on function public.overture_status_of(text, text, text, integer) to authenticated, service_role;
grant execute on function public.collect_may_write() to authenticated, service_role;
grant execute on function public.collect_refresh() to authenticated, service_role;
grant execute on function public.collect_selected_keywords(text[], text[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_place_scope(text[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_kw_counts(text[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_keyword_nodes(text, text, text[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_places(text, text, text, text[], text[], bigint[], integer, integer) to authenticated, service_role;
grant execute on function public.collect_overture(bigint, text, text) to authenticated, service_role;
grant execute on function public.collect_footer(text[], text[], bigint[], text[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_set_keywords(text[], text[], bigint[], smallint, boolean) to authenticated;

-- first fill of the counts (reads tasks / locations / location_stats; writes only the two NEW summary tables)
select public.collect_refresh();

commit;

notify pgrst, 'reload schema';

-- =====================================================================================================
-- Read-only checks after running:
--   select * from public.collect_keyword_nodes('cat') limit 20;
--   select * from public.collect_places();                    -- countries
--   select * from public.collect_places('AU');                -- states
--   select * from public.collect_overture(2, 'AU', 'ACT') where overture_flagged > 0;   -- Jervis Bay etc. = flagged
--   select public.collect_footer();
-- =====================================================================================================
