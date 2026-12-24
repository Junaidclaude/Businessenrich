-- collect_5.sql : Collect page switches to YOUR category list (Business Category > Subcategory > keyword).
-- ADDITIONS / REPLACE ONLY. Nothing dropped or deleted. Old columns (final_category_id) stay as they are.
-- Old code of the view + 2 functions is saved in _archive/backups_2026-12-22/collect_before_collect_5_<time>.sql
--
--  1 keywords: every keyword of your list (category_keywords) that has no keyword row yet gets one
--    (kind KEYWORD, priority 2 = Normal, active, category_item_id = its subcategory)  -> about 1,214 new rows
--  2 view collect_keyword_tree: same 10 columns (+ category_item_id at the end), now from YOUR list:
--      cat_key  = Business Category id (C01 ...)     cat_name = its name
--      sub_key  = subcategory id (G0001 / O0001)     sub_name = its name
--                 (a subcategory with only ONE keyword is not an extra level: the keyword sits in the Business Category)
--      source   = google (your base list) | overture (new from Overture) | old (old list only, not in yours) | own
--      keywords with no subcategory: 'old' = "Old list (not in your list)", own keywords = "Own keywords"
--  3 collect_keyword_biz / collect_place_biz: Overture businesses are matched on category_item_id (was
--    final_category_id); the rest of the code is exactly the live code.

begin;

-- 1 ---------------------------------------------------------------------------------------------------------------
insert into public.keywords (text, kind, priority, is_active, category_item_id)
select distinct on (lower(btrim(ck.keyword))) btrim(ck.keyword), 'KEYWORD', 2, true, ck.item_id
from public.category_keywords ck
join public.category_items i on i.id = ck.item_id
where btrim(ck.keyword) <> ''
  and not exists (select 1 from public.keywords k where k.kind = 'KEYWORD' and lower(k.text) = lower(btrim(ck.keyword)))
order by lower(btrim(ck.keyword)), (lower(ck.keyword) = lower(i.name)) desc, i.sort, ck.sort;

-- 2 ---------------------------------------------------------------------------------------------------------------
create or replace view public.collect_keyword_tree with (security_invoker = true) as
with n as (select category_item_id, count(*) as kws from public.keywords
           where kind = 'KEYWORD' and category_item_id is not null group by 1)
select k.id as keyword_id,
       k.text as keyword,
       k.priority,
       k.is_active,
       k.final_category_id,
       case when i.id is not null then i.source
            when k.final_category_id is not null then 'old'
            else 'own' end as source,
       case when i.id is not null then i.group_id
            when k.final_category_id is not null then 'old'
            else 'own' end as cat_key,
       case when i.id is not null then g.name
            when k.final_category_id is not null then 'Old list (not in your list)'
            else 'Own keywords' end as cat_name,
       case when n.kws > 1 then i.id end as sub_key,
       case when n.kws > 1 then i.name end as sub_name,
       k.category_item_id
from public.keywords k
left join public.category_items i on i.id = k.category_item_id
left join public.category_groups g on g.id = i.group_id
left join n on n.category_item_id = k.category_item_id
where k.kind = 'KEYWORD';
revoke all on public.collect_keyword_tree from anon;
grant select on public.collect_keyword_tree to authenticated;

-- 3 ---------------------------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.collect_keyword_biz(p_level text DEFAULT 'cat'::text, p_parent text DEFAULT NULL::text, p_states text[] DEFAULT NULL::text[], p_loc_ids bigint[] DEFAULT NULL::bigint[], p_kw_ids bigint[] DEFAULT NULL::bigint[])
 RETURNS TABLE(node_key text, overture_biz bigint, google_biz bigint)
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
    with sc as (select * from public.collect_place_scope(p_states, p_loc_ids)),
    t as (
        select tr.keyword_id, tr.category_item_id,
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
        select b.id, b.source, b.category_item_id
        from public.businesses b
        join public.locations l on l.id = b.location_id
        cross join sc
        where b.merged_into_id is null
          and (sc.all_places or (l.country || '|' || l.state) = any (sc.full_states) or l.id = any (sc.extra_loc_ids))
    ),
    ov as (select y.nk, count(distinct y.id) as n from (
               select t.nk, b.id from b join t on t.category_item_id = b.category_item_id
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
$function$
;

CREATE OR REPLACE FUNCTION public.collect_place_biz(p_country text DEFAULT NULL::text, p_state text DEFAULT NULL::text, p_loc_ids bigint[] DEFAULT NULL::bigint[], p_cats text[] DEFAULT NULL::text[], p_subs text[] DEFAULT NULL::text[], p_ids bigint[] DEFAULT NULL::bigint[])
 RETURNS TABLE(node_key text, overture_biz bigint, google_biz bigint)
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
    with allk as (select coalesce(cardinality(p_cats), 0) + coalesce(cardinality(p_subs), 0)
                         + coalesce(cardinality(p_ids), 0) = 0 as yes),
    k as (select t.keyword_id, t.category_item_id from public.collect_keyword_tree t
          where t.keyword_id in (select s.keyword_id from public.collect_selected_keywords(p_cats, p_subs, p_ids) s)),
    b as (
        select b.id, b.source, b.category_item_id,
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
                              and (allk.yes or b.category_item_id in (select category_item_id from k)
                                   or exists (select 1 from public.business_keywords bk
                                              where bk.business_id = b.id and bk.match_via in ('overture_category', 'overture_name')
                                                and bk.keyword_id in (select keyword_id from k))))::bigint,
           count(*) filter (where b.source in ('google', 'both')
                              and (allk.yes or exists (select 1 from public.business_keywords bk
                                                       where bk.business_id = b.id and bk.match_via = 'google_search'
                                                         and bk.keyword_id in (select keyword_id from k))))::bigint
    from b cross join allk
    group by b.nk;
$function$
;

revoke all on function public.collect_keyword_biz(text, text, text[], bigint[], bigint[]) from public, anon;
revoke all on function public.collect_place_biz(text, text, bigint[], text[], text[], bigint[]) from public, anon;
grant execute on function public.collect_keyword_biz(text, text, text[], bigint[], bigint[]) to authenticated, service_role;
grant execute on function public.collect_place_biz(text, text, bigint[], text[], text[], bigint[]) to authenticated, service_role;

commit;

notify pgrst, 'reload schema';
