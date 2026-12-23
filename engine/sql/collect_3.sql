-- =====================================================================================================
-- collect_3.sql  (after collect_1.sql)  -  add-only / replace, safe to run twice
--
--   1. overture_status_of(): NO 'flagged' any more. Every place with an Overture release is 'done', whatever its
--      point or row count ("take all the data there is"). Same signature, so every caller keeps working.
--   2. collect_keyword_search(): find keywords by text, with the same counts as collect_keyword_nodes.
--   3. collect_refresh(): re-count, so collect_place_counts.overture_flagged becomes 0 (column stays, unused).
--
-- collect_2_overture_flag.sql is withdrawn (never run). No DROP of data, no DELETE, no TRUNCATE.
-- No keys, e-mails or URLs in this file.
-- =====================================================================================================

begin;

do $$
begin
    if to_regclass('public.collect_place_counts') is null then
        raise exception 'run engine/sql/collect_1.sql first';
    end if;
end
$$;

-- 1. the ONE Overture status rule, without 'flagged' --------------------------------------------------------------
create or replace function public.overture_status_of(p_release text, p_active text, p_coord_flag text, p_rows integer)
returns text
language sql
immutable
set search_path = ''
as $$
    select case
        when coalesce(p_active, '') <> '' then p_active                       -- queued / running
        when p_release is null then 'not done'
        else 'done'                                                           -- p_coord_flag / p_rows: kept for callers
    end;
$$;

-- 2. keyword search (the tree shows search results flat, with the category path) ----------------------------------
create or replace function public.collect_keyword_search(
    p_q text, p_states text[] default null, p_loc_ids bigint[] default null, p_limit integer default 100)
returns table (node_key text, label text, node_kind text, source text, priority smallint, paused boolean,
               leaves bigint, active_leaves bigint, places bigint, pairs bigint, done bigint, covered bigint,
               failed bigint, blocked bigint, todo bigint, done_pct numeric, covered_pct numeric, has_children boolean,
               path text)
language sql
stable
security invoker
set search_path = ''
as $$
    with q as (select nullif(btrim(coalesce(p_q, '')), '') as v),
    sc as (select n_locations as n from public.collect_place_scope(p_states, p_loc_ids)),
    m as (
        select tr.* from public.collect_keyword_tree tr, q
        where q.v is not null and tr.keyword ilike '%' || q.v || '%'
        order by (tr.keyword ilike q.v || '%') desc, tr.keyword
        limit greatest(1, least(coalesce(p_limit, 100), 300))
    ),
    c as (select * from public.collect_kw_counts(p_states, p_loc_ids))
    select 'kw:' || m.keyword_id, m.keyword, 'keyword', m.source, m.priority::smallint, not m.is_active,
           1::bigint, (case when m.is_active then 1 else 0 end)::bigint, sc.n, sc.n,
           coalesce(c.done, 0)::bigint, coalesce(c.covered, 0)::bigint, coalesce(c.failed, 0)::bigint,
           coalesce(c.blocked, 0)::bigint,
           (case when m.is_active then greatest(0, sc.n - coalesce(c.done, 0) - coalesce(c.covered, 0) - coalesce(c.paused, 0))
                 else 0 end)::bigint,
           round(100.0 * coalesce(c.done, 0) / nullif(sc.n, 0), 2),
           round(100.0 * coalesce(c.covered, 0) / nullif(sc.n, 0), 2),
           false,
           m.cat_name || coalesce(' › ' || m.sub_name, '')
    from m cross join sc
    left join c on c.keyword_id = m.keyword_id
    order by (m.keyword ilike (select v from q) || '%') desc, m.keyword;
$$;

revoke all on function public.collect_keyword_search(text, text[], bigint[], integer) from public, anon;
grant execute on function public.collect_keyword_search(text, text[], bigint[], integer) to authenticated, service_role;

-- 3. re-count with the new rule (writes only collect_summary / collect_place_counts) -------------------------------
select public.collect_refresh();

commit;

notify pgrst, 'reload schema';

-- Read-only checks after running:
--   select state, overture_done, overture_flagged from public.collect_place_counts where state = 'ACT';  -- 173, 0
--   select * from public.collect_keyword_search('mental');
