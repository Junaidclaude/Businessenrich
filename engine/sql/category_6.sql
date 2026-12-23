-- category_6.sql : no category is shown in two places any more
-- Add-only, safe to run twice. Nothing is deleted and no category changes; only where it is SHOWN.
-- 5 Overture groups had no category of their own and were mapped to a Google category that also sits in a
-- Google Sub (Event venue, Market, Media company, Public Utility Company, Storage facility). They were shown twice:
-- as the Overture group and as the Google category. Now the group is not shown; its categories go into that Google
-- Sub (e.g. the Overture media categories go into "Media", next to "Media company").
-- Used by the Categories page tree and the Collect keyword tree (both read category_place()).

create or replace function public.category_place()
returns table (final_id text, level smallint, shown boolean, main_key text, main_name text,
               group_key text, group_name text, group_id text, group_virtual boolean,
               node_key text, has_kids boolean)
language sql
stable
set search_path = ''
as $$
    with f as (
        select c.* from public.final_categories c where c.is_active and c.duplicate_of is null
    ), prim as (
        select distinct on (p.name) p.name, p.final_id, p.tree_merged_into
        from f p where p.origin = 'google_base' and p.google_level = 'primary'
        order by p.name, p.final_id
    ), mains as (
        select 'o:' || o.overture_hierarchy as key, o.name
        from f o where o.origin = 'overture_added' and o.overture_hierarchy <> '' and strpos(o.overture_hierarchy, '>') = 0
        union all
        select 'g:' || p.final_id, p.name from prim p where p.tree_merged_into is null
    ), gsub as (
        select distinct on (s.name) s.final_id, s.name,
               coalesce(s.tree_parent, pr.tree_merged_into, 'g:' || pr.final_id) as main_key
        from f s
        left join prim pr on pr.name = s.google_primary
        where s.origin = 'google_base' and s.google_level = 'subcategory'
        order by s.name, s.final_id
    ), ogrp as (
        select x.path, 'o:' || split_part(x.path, ' > ', 1) as main_key,
               oc.final_id as own_id, oc.name as own_name, mp.final_id as map_id, mp.name as map_name,
               initcap(replace(split_part(x.path, ' > ', 2), '_', ' ')) as seg_name
        from (select distinct array_to_string(a[1:2], ' > ') as path
              from f c
              cross join lateral string_to_array(c.overture_hierarchy, ' > ') as a
              where c.origin = 'overture_added' and cardinality(a) >= 3) x
        left join f oc on oc.origin = 'overture_added' and oc.overture_hierarchy = x.path
        left join lateral (
            select m.final_id, mf.name
            from public.category_map m
            join f mf on mf.final_id = m.final_id
            where oc.final_id is null and m.source = 'overture' and m.source_path = x.path
            order by m.final_id
            limit 1
        ) mp on true
    ), ogrp2 as (
        select g.*, ss.final_id as sub_id, ss.name as sub_name, ss.main_key as sub_main
        from ogrp g
        left join lateral (
            select gs.final_id, gs.name, gs.main_key
            from gsub gs
            where g.own_id is null
              and (   (gs.main_key = g.main_key and (gs.final_id = g.map_id or lower(gs.name) = lower(g.map_name)))
                   -- the group IS a Google category inside this Google Sub: one place, the Google Sub
                   or gs.name = (select sp.google_subcategory from f sp
                                 where sp.final_id = g.map_id and sp.origin = 'google_base' and sp.google_level = 'specific'))
            order by (gs.final_id = g.map_id) desc, (gs.main_key = g.main_key) desc, gs.final_id
            limit 1
        ) ss on true
    ), placed as (
        select c.final_id,
               (case when c.origin = 'google_base'
                     then case c.google_level when 'primary' then 1 when 'subcategory' then 2 else 3 end
                     else least(cardinality(string_to_array(c.overture_hierarchy, ' > ')), 3) end)::smallint as level,
               not (c.origin = 'google_base' and c.google_level = 'primary' and c.tree_merged_into is not null) as shown,
               case when c.origin = 'google_base' then
                    case c.google_level
                        when 'primary' then coalesce(c.tree_merged_into, 'g:' || c.final_id)
                        when 'subcategory' then coalesce(c.tree_parent, pr.tree_merged_into, 'g:' || pr.final_id)
                        else su.main_key end
                    else coalesce(og.sub_main, 'o:' || split_part(c.overture_hierarchy, ' > ', 1)) end as main_key,
               case when c.origin = 'google_base' and c.google_level = 'specific' then 'g:' || su.final_id
                    when c.origin = 'overture_added' and cardinality(string_to_array(c.overture_hierarchy, ' > ')) >= 3
                    then coalesce('g:' || og.sub_id, 'o:' || og.path) end as group_key,
               case when c.origin = 'google_base' and c.google_level = 'specific' then su.name
                    when og.path is not null then coalesce(og.sub_name, og.own_name, og.map_name, og.seg_name) end as group_name,
               case when c.origin = 'google_base' and c.google_level = 'specific' then su.final_id
                    when og.path is not null then coalesce(og.sub_id, og.own_id, og.map_id) end as group_id,
               coalesce(og.path is not null and og.own_id is null and og.sub_id is null, false) as group_virtual,
               case when c.origin = 'google_base' then 'g:' || c.final_id else 'o:' || c.overture_hierarchy end as node_key
        from f c
        left join prim pr on c.origin = 'google_base' and c.google_level = 'subcategory' and pr.name = c.google_primary
        left join gsub su on c.origin = 'google_base' and c.google_level = 'specific' and su.name = c.google_subcategory
        left join ogrp2 og on c.origin = 'overture_added'
                          and cardinality(string_to_array(c.overture_hierarchy, ' > ')) >= 3
                          and og.path = array_to_string((string_to_array(c.overture_hierarchy, ' > '))[1:2], ' > ')
    )
    select p.final_id, p.level, p.shown, p.main_key, coalesce(mn.name, p.main_key), p.group_key, p.group_name,
           p.group_id, p.group_virtual, p.node_key,
           p.level = 2 and exists (select 1 from placed k where k.group_key = p.node_key)
    from placed p
    left join mains mn on mn.key = p.main_key;
$$;

notify pgrst, 'reload schema';

-- the page also counts keywords per level: the compact tree gets an 8th value (1 = the category is a keyword)
create or replace function public.category_tree_compact()
returns jsonb
language sql
stable
set search_path = ''
as $$
    select coalesce(jsonb_agg(jsonb_build_array(t.node_key, t.parent_key, t.level, t.name, t.final_id, t.family, t.businesses,
                                                case when t.keyword_id is null then 0 else 1 end)
                              order by t.family, t.level, t.name, t.node_key), '[]'::jsonb)
    from public.category_tree() t;
$$;

notify pgrst, 'reload schema';
