-- category_3.sql : ONE list of Main categories (Main > Sub > Category) for the Categories AND the Collect page
-- Add-only, safe to run twice. Nothing is deleted: only two new columns say where a category sits in the one list.
-- Needs category_1.sql and category_2.sql.
--
--   * The 3 Google Main categories are merged into the Overture Main with the same meaning:
--       Retail -> Shopping, Businesses and Services -> Services and Business,
--       Automotive and Transportation -> Travel and Transportation           (final_categories.tree_merged_into)
--   * Every Google Sub category goes under ONE of the 13 Mains                 (final_categories.tree_parent):
--       1. the Main where Overture maps a group straight to this Sub (e.g. Food Services -> Lifestyle Services)
--       2. else the Main where Overture puts most of its categories (at least 2 votes and more than half)
--          (e.g. Beauty and Personal Care -> Lifestyle Services, Utility -> Community and Government)
--       3. else the Main its Google Main was merged into
--   * An Overture Sub group that has no category of its own and IS a Google Sub (same category or same name) in the
--     same Main is shown once, as the Google Sub (e.g. Financial, Professional Service, Parking, Legal Services).
--   Only empty values are filled, so a later change by hand is kept when this file is run again.

alter table public.final_categories add column if not exists tree_parent text;
alter table public.final_categories add column if not exists tree_merged_into text;
comment on column public.final_categories.tree_parent is
    'node key of the parent in the one category list (o:<overture path> or g:<final_id>); empty = the natural parent';
comment on column public.final_categories.tree_merged_into is
    'this Main category is not shown: it is the same group as this node key (o:<overture path>)';

-- 1) Google Main categories -> the Overture Main with the same meaning
update public.final_categories p
set tree_merged_into = x.target
from (values ('Retail', 'o:shopping'),
             ('Businesses and Services', 'o:services_and_business'),
             ('Automotive and Transportation', 'o:travel_and_transportation')) as x (name, target)
where p.origin = 'google_base' and p.google_level = 'primary' and p.name = x.name
  and p.tree_merged_into is null and p.tree_parent is null
  and exists (select 1 from public.final_categories o
              where o.origin = 'overture_added' and o.is_active and o.overture_hierarchy = substr(x.target, 3));

-- 2) every Google Sub category -> one of the Mains
with s as (
    select c.final_id, c.name, c.google_primary
    from public.final_categories c
    where c.origin = 'google_base' and c.google_level = 'subcategory'
      and c.tree_parent is null and c.tree_merged_into is null
), direct as (
    select distinct on (s.final_id) s.final_id, split_part(m.source_path, ' > ', 1) as l1
    from s
    join public.category_map m on m.source = 'overture' and m.final_id = s.final_id
    group by s.final_id, split_part(m.source_path, ' > ', 1)
    order by s.final_id, count(*) desc, 2
), votes as (
    select s.final_id, split_part(m.source_path, ' > ', 1) as l1, count(*) as n
    from s
    join public.final_categories sp
      on sp.origin = 'google_base' and sp.google_level = 'specific' and sp.google_subcategory = s.name
    join public.category_map m on m.source = 'overture' and m.final_id = sp.final_id
    group by 1, 2
), best as (
    select distinct on (v.final_id) v.final_id, v.l1, v.n, sum(v.n) over (partition by v.final_id) as tot
    from votes v
    order by v.final_id, v.n desc, v.l1
), pick as (
    select s.final_id,
           coalesce('o:' || d.l1,
                    case when b.n >= 2 and b.n * 2 > b.tot then 'o:' || b.l1 end,
                    pr.tree_merged_into) as target
    from s
    left join direct d on d.final_id = s.final_id
    left join best b on b.final_id = s.final_id
    left join public.final_categories pr
      on pr.origin = 'google_base' and pr.google_level = 'primary' and pr.name = s.google_primary
)
update public.final_categories c
set tree_parent = p.target
from pick p
where c.final_id = p.final_id and p.target is not null
  and exists (select 1 from public.final_categories o
              where o.origin = 'overture_added' and o.is_active and o.overture_hierarchy = substr(p.target, 3));

-- 3) where every active category sits in the one list (used by the Categories page AND the Collect keyword tree)
--    level 1 = Main, 2 = Sub, 3 = Category; group_* = the Sub a level-3 category is shown under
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
        select g.*, ss.final_id as sub_id, ss.name as sub_name
        from ogrp g
        left join lateral (
            select gs.final_id, gs.name
            from gsub gs
            where g.own_id is null and gs.main_key = g.main_key
              and (gs.final_id = g.map_id or lower(gs.name) = lower(g.map_name))
            order by (gs.final_id = g.map_id) desc, gs.final_id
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
                    else 'o:' || split_part(c.overture_hierarchy, ' > ', 1) end as main_key,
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

-- 4) the Categories page structure, now from the one list (same columns as before)
create or replace function public.category_tree()
returns table (node_key text, parent_key text, level smallint, name text, final_id text, family text,
               keyword_id bigint, businesses bigint)
language sql
stable
set search_path = ''
as $$
    with p as (
        select * from public.category_place()
    ), biz as (
        select b.final_category_id as fid, count(*) as n
        from public.businesses b
        where b.merged_into_id is null and b.final_category_id is not null
        group by 1
    ), kw as (
        select distinct on (k.final_category_id) k.final_category_id as fid, k.id
        from public.keywords k
        where k.final_category_id is not null and k.kind = 'KEYWORD'
        order by k.final_category_id, k.id
    ), n as (
        select p.node_key,
               case p.level when 1 then null when 2 then p.main_key else p.group_key end as parent_key,
               p.level, c.name, c.final_id,
               case when c.origin = 'google_base' then 'google' else 'overture' end as family
        from p
        join public.final_categories c on c.final_id = p.final_id
        where p.shown
        union all
        select v.* from (
            select distinct on (p.group_key) p.group_key, p.main_key, 2::smallint, p.group_name, p.group_id, 'overture'::text
            from p
            where p.shown and p.group_virtual
            order by p.group_key
        ) v
    )
    select n.node_key, n.parent_key, n.level, n.name, n.final_id, n.family, kw.id, coalesce(biz.n, 0)
    from n
    left join kw on kw.fid = n.final_id
    left join biz on biz.fid = n.final_id
    order by n.level, n.name, n.node_key;
$$;

-- 5) the Collect keyword tree from the same one list (same columns; Collect shows Main > Sub > keyword)
create or replace view public.collect_keyword_tree with (security_invoker = true) as
select k.id as keyword_id,
       k.text as keyword,
       k.priority,
       k.is_active,
       k.final_category_id,
       case when f.origin = 'google_base' then 'google'
            when f.origin is not null and nullif(f.overture_hierarchy, '') is not null then 'overture'
            else 'own' end as source,
       coalesce(p.main_key, 'own') as cat_key,
       coalesce(p.main_name, 'Own keywords') as cat_name,
       case when p.level = 3 then p.group_key when p.has_kids then p.node_key end as sub_key,  -- a Sub's own keyword
       case when p.level = 3 then p.group_name when p.has_kids then c.name end as sub_name     -- sits inside it
from public.keywords k
left join public.final_categories f on f.final_id = k.final_category_id
left join public.category_place() p on p.final_id = k.final_category_id
left join public.final_categories c on c.final_id = p.final_id
where k.kind = 'KEYWORD';

-- 6) saved Collect ticks: old Google keys -> the new ones (same keywords stay ticked)
--    old Sub key = a Google category id (G1234)       -> the keyword(s) of that category
--    old Main key 'g:<Google Sub name>'                -> the new Sub key 'g:<its id>'
--    old Main key 'g:<Google Main name>'               -> the Main it was merged into
update public.collect_selection s
set kw_ids = array(select distinct x from unnest(s.kw_ids || coalesce(
                       (select array_agg(k.id) from public.keywords k
                        where k.kind = 'KEYWORD' and k.final_category_id = any (s.kw_subs)
                          and k.final_category_id ~ '^G[0-9]{4}$'), '{}'::bigint[])) as x order by 1),
    kw_subs = array(select x from unnest(s.kw_subs) as x where x !~ '^G[0-9]{4}$')
              || array(select 'g:' || c.final_id from unnest(s.kw_cats) as x
                       join public.final_categories c on c.origin = 'google_base' and c.google_level = 'subcategory'
                                                     and 'g:' || c.name = x),
    kw_cats = array(select x from unnest(s.kw_cats) as x where x not like 'g:%')
              || array(select c.tree_merged_into from unnest(s.kw_cats) as x
                       join public.final_categories c on c.origin = 'google_base' and c.google_level = 'primary'
                                                     and 'g:' || c.name = x and c.tree_merged_into is not null)
where exists (select 1 from unnest(s.kw_subs) as x where x ~ '^G[0-9]{4}$')
   or exists (select 1 from unnest(s.kw_cats) as x where x like 'g:%');

-- 7) a new category cannot go under a merged Main
create or replace function public.add_category(p_parent_key text, p_name text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_name text := regexp_replace(btrim(coalesce(p_name, '')), '\s+', ' ', 'g');
    v_key  text := btrim(coalesce(p_parent_key, ''));
    v_par  public.final_categories%rowtype;
    v_path text;
    v_lvl  integer;
    v_id   text;
    v_seg  text;
    v_kw   bigint;
    v_dup  text;
    v_note text := '';
begin
    if not public.collect_may_write() then
        raise exception 'add_category: admins only';
    end if;
    if length(v_name) < 2 or length(v_name) > 80 then
        raise exception 'add_category: the name must be 2 to 80 characters';
    end if;
    select c.final_id || ' ' || c.name into v_dup
    from public.final_categories c
    where c.is_active and c.duplicate_of is null and lower(c.name) = lower(v_name)
    limit 1;
    if v_dup is not null then
        raise exception 'add_category: this category exists already (%) - pick it instead', v_dup;
    end if;

    perform pg_catalog.pg_advisory_xact_lock(4242002);                -- one new id at a time

    if v_key like 'g:%' then
        select c.* into v_par from public.final_categories c
        where c.final_id = substr(v_key, 3) and c.origin = 'google_base' and c.is_active and c.duplicate_of is null
          and c.tree_merged_into is null;                              -- a merged Main is not in the list any more
        if v_par.final_id is null or v_par.google_level not in ('primary', 'subcategory') then
            raise exception 'add_category: a new category can only go under a Main or Sub category (%)', v_key;
        end if;
        select 'G' || lpad((coalesce(max(substr(c.final_id, 2)::integer), 0) + 1)::text, 4, '0') into v_id
        from public.final_categories c where c.final_id like 'G%';
        insert into public.final_categories (final_id, name, origin, google_level, google_primary, google_subcategory,
                                             decided_by, flag_note)
        values (v_id, v_name, 'google_base',
                case v_par.google_level when 'primary' then 'subcategory' else 'specific' end,
                case v_par.google_level when 'primary' then v_par.name else v_par.google_primary end,
                case v_par.google_level when 'primary' then v_name else v_par.name end,
                'user', 'added on the Categories page');
    elsif v_key like 'o:%' then
        v_path := substr(v_key, 3);
        v_lvl := cardinality(string_to_array(v_path, ' > '));
        if v_lvl not in (1, 2) or not exists (
               select 1 from public.final_categories c
               where c.origin = 'overture_added' and c.is_active and c.duplicate_of is null
                 and (c.overture_hierarchy = v_path or c.overture_hierarchy like v_path || ' > %')) then
            raise exception 'add_category: a new category can only go under a Main or Sub category (%)', v_key;
        end if;
        v_seg := btrim(regexp_replace(lower(v_name), '[^a-z0-9]+', '_', 'g'), '_');
        if v_seg = '' then
            raise exception 'add_category: the name needs letters or digits';
        end if;
        if exists (select 1 from public.final_categories c where c.overture_hierarchy = v_path || ' > ' || v_seg) then
            raise exception 'add_category: % exists already under this category', v_name;
        end if;
        select 'O' || lpad((coalesce(max(substr(c.final_id, 2)::integer), 0) + 1)::text, 4, '0') into v_id
        from public.final_categories c where c.final_id like 'O%';
        insert into public.final_categories (final_id, name, origin, overture_hierarchy, decided_by, flag_note)
        values (v_id, v_name, 'overture_added', v_path || ' > ' || v_seg, 'user', 'added on the Categories page');
    else
        raise exception 'add_category: unknown parent %', v_key;
    end if;

    -- keyword = category: the new category can be searched on Google like every other one
    if exists (select 1 from public.keywords k where k.kind = 'KEYWORD' and lower(k.text) = lower(v_name)) then
        v_note := 'a keyword with this text exists already; it was left as it is';
    else
        insert into public.keywords (text, kind, final_category_id, priority, is_active, created_by)
        values (lower(v_name), 'KEYWORD', v_id, 2, true, (select auth.uid()))
        returning id into v_kw;
    end if;

    return jsonb_build_object('final_id', v_id, 'name', v_name, 'keyword_id', v_kw, 'note', v_note);
end;
$$;

revoke all on function public.category_place() from public, anon;
grant execute on function public.category_place() to authenticated, service_role;
revoke all on function public.category_tree() from public, anon;
grant execute on function public.category_tree() to authenticated, service_role;
revoke all on function public.add_category(text, text) from public, anon;
grant execute on function public.add_category(text, text) to authenticated, service_role;

notify pgrst, 'reload schema';
