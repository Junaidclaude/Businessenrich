-- category_2.sql : one category structure (Main > Sub > Category, keyword = category) + "new category here"
-- Add-only, safe to run twice. Nothing is deleted. Needs category_1.sql.
--
-- Structure (only active categories that are not duplicates):
--   Google list   : primary (3)           > subcategory (83)       > specific
--   Overture list : level 1 (13)          > level 2                > level 3
--   A level-2 Overture node that has no own category (it was mapped to a Google category) is shown with that
--   mapped category, so "use this" still means a real category.

-- 1) the whole structure in one call (about 3,100 rows); businesses = rows whose category is exactly this one
create or replace function public.category_tree()
returns table (node_key text, parent_key text, level smallint, name text, final_id text, family text,
               keyword_id bigint, businesses bigint)
language sql
stable
set search_path = ''
as $$
    with f as (
        select c.* from public.final_categories c where c.is_active and c.duplicate_of is null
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
    ), prim as (
        select distinct on (p.name) p.name, p.final_id from f p where p.origin = 'google_base' and p.google_level = 'primary'
        order by p.name, p.final_id
    ), sub as (
        select distinct on (p.name) p.name, p.final_id from f p where p.origin = 'google_base' and p.google_level = 'subcategory'
        order by p.name, p.final_id
    ), g as (
        select 'g:' || c.final_id as node_key,
               case c.google_level when 'primary' then null
                                   when 'subcategory' then 'g:' || pr.final_id
                                   else 'g:' || su.final_id end as parent_key,
               (case c.google_level when 'primary' then 1 when 'subcategory' then 2 else 3 end)::smallint as level,
               c.name, c.final_id, 'google'::text as family
        from f c
        left join prim pr on c.google_level = 'subcategory' and pr.name = c.google_primary
        left join sub su on c.google_level = 'specific' and su.name = c.google_subcategory
        where c.origin = 'google_base'
    ), op as (
        select distinct array_to_string(a[1:i], ' > ') as path, i as lvl, a[i] as seg
        from f c
        cross join lateral string_to_array(c.overture_hierarchy, ' > ') as a
        cross join lateral generate_series(1, least(cardinality(a), 3)) as i
        where c.origin = 'overture_added' and c.overture_hierarchy <> ''
    ), o as (
        select 'o:' || op.path as node_key,
               case when op.lvl > 1 then 'o:' || array_to_string((string_to_array(op.path, ' > '))[1:op.lvl - 1], ' > ') end as parent_key,
               op.lvl::smallint as level,
               coalesce(oc.name, mc.name, initcap(replace(op.seg, '_', ' '))) as name,
               coalesce(oc.final_id, mc.final_id) as final_id,
               'overture'::text as family
        from op
        left join f oc on oc.origin = 'overture_added' and oc.overture_hierarchy = op.path
        left join lateral (
            select m.final_id, mf.name
            from public.category_map m
            join f mf on mf.final_id = m.final_id
            where oc.final_id is null and m.source = 'overture' and m.source_path = op.path
            order by m.final_id
            limit 1
        ) mc on true
    )
    select t.node_key, t.parent_key, t.level, t.name, t.final_id, t.family, kw.id, coalesce(biz.n, 0)
    from (select * from g union all select * from o) t
    left join kw on kw.fid = t.final_id
    left join biz on biz.fid = t.final_id
    order by t.family, t.level, t.name;
$$;

-- 2) admin: add a new category under a Main (level 1) or Sub (level 2) node; it also becomes a keyword
--    p_parent_key: 'g:<final_id>' (Google primary / subcategory) or 'o:<overture path>' (level 1 or 2)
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
        where c.final_id = substr(v_key, 3) and c.origin = 'google_base' and c.is_active and c.duplicate_of is null;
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

-- 3) review list again, with better suggestions: "similar name" now means a shared word (mental, health, ...),
--    not letter-trigrams (those suggested "Metal heat treating service" for "Mental health service")
create or replace function public.google_category_list()
returns table (google_category text, businesses bigint, no_category bigint, auto_set bigint,
               final_id text, final_name text, method text, suggestions jsonb)
language sql
stable
set search_path = ''
as $$
    with gb as (                                   -- businesses with a Google category: read once
        select b.id, b.google_category as gc, b.final_category_id as fid, fs.note
        from public.businesses b
        left join lateral (
            select f.note from public.field_sources f
            where f.business_id = b.id and f.field = 'final_category_id' and f.is_current
              and f.value = b.final_category_id and f.note like 'auto:%'
            limit 1
        ) fs on true
        where b.merged_into_id is null and coalesce(b.google_category, '') <> ''
    ), g as (
        select gb.gc, count(*) as n,
               count(*) filter (where gb.fid is null) as empty_n,
               count(*) filter (where gb.note like 'auto: google category%') as auto_n
        from gb
        group by gb.gc
    ), ev as (                                     -- the same business already got this category from Overture
        select e.gc, e.fid, e.cnt, row_number() over (partition by e.gc order by e.cnt desc, e.fid) as rn
        from (select gb.gc, gb.fid, count(*) as cnt from gb
              where gb.fid is not null and gb.note is null group by gb.gc, gb.fid) e
    ), words as (                                  -- real words of the Google text (generic ones ignored)
        select distinct g.gc, x.w
        from g
        cross join lateral regexp_split_to_table(lower(g.gc), '[^a-z0-9]+') as x (w)
        where length(x.w) >= 4
          and x.w not in ('service', 'services', 'center', 'centre', 'store', 'shop', 'company', 'organization',
                          'organisation', 'clinic', 'office', 'supplier', 'agency', 'with', 'from', 'shops',
                          'stores', 'business')
    ), wm as (                                     -- categories that share a word, best 4 per Google text
        select r.* from (
            select h.gc, h.final_id, h.name, h.hit, h.score,
                   row_number() over (partition by h.gc order by h.score desc, h.name) as rn
            from (select w.gc, fc.final_id, fc.name, string_agg(w.w, ', ' order by w.w) as hit,
                         count(*)::real + extensions.similarity(lower(fc.name), lower(w.gc)) as score
                  from words w
                  join public.final_categories fc
                    on fc.name ~* ('\m' || left(w.w, 6)) and fc.is_active and fc.duplicate_of is null
                  group by w.gc, fc.final_id, fc.name) h
        ) r
        where r.rn <= 4
    ), sug as (
        select s.gc, jsonb_agg(jsonb_build_object('final_id', s.final_id, 'name', s.name, 'why', s.why)
                               order by s.rk, s.score desc) as list
        from (select ev.gc, ev.fid as final_id, fc.name, 'Overture gave it to ' || ev.cnt || ' of these' as why,
                     1 as rk, ev.cnt::real as score
              from ev join public.final_categories fc on fc.final_id = ev.fid
              where ev.rn <= 3
              union all
              select wm.gc, wm.final_id, wm.name, 'name has: ' || wm.hit, 2, wm.score from wm) s
        group by s.gc
    )
    select g.gc, g.n, g.empty_n, g.auto_n, m.final_id, f.name, m.method, coalesce(sug.list, '[]'::jsonb)
    from g
    left join lateral public.google_category_match(g.gc) m on true
    left join public.final_categories f on f.final_id = m.final_id
    left join sug on sug.gc = g.gc
    order by (m.final_id is null) desc, g.n desc, g.gc;
$$;

-- 4) the same structure as ONE value (the API returns at most 1,000 rows per call; the tree has ~3,100)
--    each item: [node_key, parent_key, level, name, final_id, family, businesses]
create or replace function public.category_tree_compact()
returns jsonb
language sql
stable
set search_path = ''
as $$
    select coalesce(jsonb_agg(jsonb_build_array(t.node_key, t.parent_key, t.level, t.name, t.final_id, t.family, t.businesses)
                              order by t.family, t.level, t.name, t.node_key), '[]'::jsonb)
    from public.category_tree() t;
$$;

revoke all on function public.category_tree_compact() from public, anon;
grant execute on function public.category_tree_compact() to authenticated, service_role;
revoke all on function public.category_tree() from public, anon;
revoke all on function public.add_category(text, text) from public, anon;
revoke all on function public.google_category_list() from public, anon;
grant execute on function public.category_tree() to authenticated, service_role;
grant execute on function public.add_category(text, text) to authenticated, service_role;
grant execute on function public.google_category_list() to authenticated, service_role;

notify pgrst, 'reload schema';
