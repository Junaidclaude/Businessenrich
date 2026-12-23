-- =====================================================================================================
-- collect_4.sql  (after collect_1.sql + collect_3.sql)  -  add-only / replace, safe to run twice
--
--   1. collect_keyword_nodes(): a category / subcategory now shows its priority too (when all its keywords have the
--      same one; different = NULL = "mixed"). Same signature and columns.
--   2. collect_keyword_biz():  businesses FOUND per keyword node, in the ticked places:
--        overture = Overture businesses whose category (final_category_id) is the keyword's category, or that
--                   engine_tag_overture tagged with the keyword (business_keywords overture_category / overture_name)
--        google   = Google businesses linked to the keyword (business_keywords, a Google search found them)
--   3. collect_place_biz():    the same per country / state / location, for the ticked keywords
--      (nothing ticked = all keywords = every business of the place).
-- Read-only functions (SECURITY INVOKER: Row Level Security applies). No DROP of data, no DELETE, no TRUNCATE.
-- No keys, e-mails or URLs in this file.
-- =====================================================================================================

begin;

do $$
begin
    if to_regprocedure('public.collect_keyword_search(text, text[], bigint[], integer)') is null then
        raise exception 'run engine/sql/collect_1.sql and collect_3.sql first';
    end if;
end
$$;

-- 1. keyword tree level (unchanged except the priority of a group) --------------------------------------------------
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
           case when min(t.priority) = max(t.priority) then min(t.priority) end,      -- NULL = mixed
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

-- 2. businesses found per keyword node, in the ticked places ----------------------------------------------------------
-- p_level: 'cat' | 'sub' | 'kw' (as collect_keyword_nodes) or 'ids' (the keywords p_kw_ids, keys 'kw:<id>').
create or replace function public.collect_keyword_biz(
    p_level text default 'cat', p_parent text default null,
    p_states text[] default null, p_loc_ids bigint[] default null, p_kw_ids bigint[] default null)
returns table (node_key text, overture_biz bigint, google_biz bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    with sc as (select * from public.collect_place_scope(p_states, p_loc_ids)),
    t as (
        select tr.keyword_id, tr.final_category_id,
               case p_level when 'cat' then tr.cat_key
                            when 'sub' then coalesce(tr.sub_key, 'kw:' || tr.keyword_id)
                            else 'kw:' || tr.keyword_id end as nk
        from public.collect_keyword_tree tr
        where p_level = 'cat'
           or (p_level = 'sub' and tr.cat_key = p_parent)
           or (p_level = 'kw' and tr.sub_key = p_parent)
           or (p_level = 'ids' and tr.keyword_id = any (p_kw_ids))
    ),
    b as (
        select b.id, b.source, b.final_category_id
        from public.businesses b
        join public.locations l on l.id = b.location_id
        cross join sc
        where b.merged_into_id is null
          and (sc.all_places or (l.country || '|' || l.state) = any (sc.full_states) or l.id = any (sc.extra_loc_ids))
    ),
    ov as (select y.nk, count(distinct y.id) as n from (
               select t.nk, b.id from b join t on t.final_category_id = b.final_category_id
               where b.source in ('overture', 'both')
               union all                                               -- + keywords tagged by engine_tag_overture
               select t.nk, b.id from b
               join public.business_keywords bk on bk.business_id = b.id and bk.match_via in ('overture_category', 'overture_name')
               join t on t.keyword_id = bk.keyword_id
               where b.source in ('overture', 'both')) y
           group by y.nk),
    gg as (select t.nk, count(distinct b.id) as n from b
           join public.business_keywords bk on bk.business_id = b.id and bk.match_via = 'google_search'
           join t on t.keyword_id = bk.keyword_id
           where b.source in ('google', 'both') group by t.nk)
    select x.nk, coalesce(ov.n, 0)::bigint, coalesce(gg.n, 0)::bigint
    from (select distinct nk from t) x
    left join ov on ov.nk = x.nk
    left join gg on gg.nk = x.nk;
$$;

-- 3. businesses found per place, for the ticked keywords ---------------------------------------------------------------
-- Level like collect_places: no country -> countries; country -> its states; country + state -> its locations.
-- p_loc_ids given (search results) -> those locations. Nothing ticked = every business of the place.
create or replace function public.collect_place_biz(
    p_country text default null, p_state text default null, p_loc_ids bigint[] default null,
    p_cats text[] default null, p_subs text[] default null, p_ids bigint[] default null)
returns table (node_key text, overture_biz bigint, google_biz bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    with allk as (select coalesce(cardinality(p_cats), 0) + coalesce(cardinality(p_subs), 0)
                         + coalesce(cardinality(p_ids), 0) = 0 as yes),
    k as (select t.keyword_id, t.final_category_id from public.collect_keyword_tree t
          where t.keyword_id in (select s.keyword_id from public.collect_selected_keywords(p_cats, p_subs, p_ids) s)),
    b as (
        select b.id, b.source, b.final_category_id,
               case when p_loc_ids is not null or (p_country is not null and p_state is not null) then 'loc:' || l.id
                    when p_country is not null then l.country || '|' || l.state
                    else l.country end as nk
        from public.businesses b
        join public.locations l on l.id = b.location_id
        where b.merged_into_id is null
          and (p_loc_ids is null or l.id = any (p_loc_ids))
          and (p_loc_ids is not null or p_country is null or l.country = p_country)
          and (p_loc_ids is not null or p_state is null or l.state = p_state)
    )
    select b.nk,
           count(*) filter (where b.source in ('overture', 'both')
                              and (allk.yes or b.final_category_id in (select final_category_id from k)
                                   or exists (select 1 from public.business_keywords bk
                                              where bk.business_id = b.id and bk.match_via in ('overture_category', 'overture_name')
                                                and bk.keyword_id in (select keyword_id from k))))::bigint,
           count(*) filter (where b.source in ('google', 'both')
                              and (allk.yes or exists (select 1 from public.business_keywords bk
                                                       where bk.business_id = b.id and bk.match_via = 'google_search'
                                                         and bk.keyword_id in (select keyword_id from k))))::bigint
    from b cross join allk
    group by b.nk;
$$;

revoke all on function public.collect_keyword_biz(text, text, text[], bigint[], bigint[]) from public, anon;
revoke all on function public.collect_place_biz(text, text, bigint[], text[], text[], bigint[]) from public, anon;
grant execute on function public.collect_keyword_biz(text, text, text[], bigint[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_place_biz(text, text, bigint[], text[], text[], bigint[]) to authenticated, service_role;

commit;

notify pgrst, 'reload schema';

-- Read-only checks after running:
--   select * from public.collect_keyword_nodes('cat') where node_key = 'own';                 -- priority 2
--   select * from public.collect_keyword_biz('cat') order by overture_biz desc limit 5;
--   select * from public.collect_place_biz('AU', null, null, array['own']);                   -- mental health per state
