-- category_1.sql : Google businesses get OUR category (businesses.final_category_id)
-- Add-only, safe to run twice. Nothing is deleted. A category that Overture gave is never overwritten.
--
-- Rule for a business that has Google data (google_category or found by a Google search) and NO category yet:
--   1. the search keyword's own category (keywords.final_category_id)       -> "search category = primary"
--   2. else Google's own category text (businesses.google_category) through the map:
--        admin choice  >  google map  >  overture map (same name / old Overture names)  >  same name
--   3. else the keyword's default category (keywords.default_category_id, chosen on /admin/categories)
-- Every value set here is also written to field_sources (field 'final_category_id', note 'auto: ...').
-- A later admin choice re-applies ONLY rows whose current category came from this rule.

-- 0) default category for an own keyword (e.g. "mental health"): used only when rules 1 and 2 give nothing
alter table public.keywords
    add column if not exists default_category_id text references public.final_categories (final_id);

-- 1) one Google category text -> our category
create or replace function public.google_category_match(p_cat text)
returns table (final_id text, method text)
language sql
stable
set search_path = ''
as $$
    with k as (
        select nullif(btrim(p_cat), '') as c,
               btrim(regexp_replace(lower(btrim(coalesce(p_cat, ''))), '[^a-z0-9]+', '_', 'g'), '_') as snake
    ), hits as (
        select coalesce(f.duplicate_of, m.final_id) as final_id,
               case when m.decided_by = 'user' then 'admin choice' else 'google map' end as method,
               case when m.decided_by = 'user' then 1 else 2 end as rnk,
               m.created_at as at
        from k
        join public.category_map m on m.source = 'google' and lower(m.source_category) = lower(k.c)
        join public.final_categories f on f.final_id = m.final_id
        union all
        select m.final_id, 'overture map', 3, m.created_at
        from k
        join public.category_map m
          on m.source = 'overture'
         and (m.source_category = k.snake
              or lower(m.source_display_name) = lower(k.c)
              or k.snake = any (m.legacy_overture_names))
        join public.final_categories f on f.final_id = m.final_id and f.is_active and f.duplicate_of is null
        union all
        select f.final_id, 'same name', 4, f.created_at
        from k
        join public.final_categories f on lower(f.name) = lower(k.c) and f.is_active and f.duplicate_of is null
    )
    select h.final_id, h.method
    from hits h
    where h.final_id is not null
    order by h.rnk, h.at desc, h.final_id
    limit 1;
$$;

-- 2) apply the rule to all businesses with Google data (fills empty ones; updates only rows set by this rule)
create or replace function public.apply_google_categories()
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    r jsonb;
begin
    if not public.collect_may_write() then
        raise exception 'apply_google_categories: admins only';
    end if;

    with cand as (
        select b.id, b.google_category, b.final_category_id, b.google_place_key
        from public.businesses b
        where b.merged_into_id is null
          and (coalesce(b.google_category, '') <> ''
               or exists (select 1 from public.business_keywords bk
                          where bk.business_id = b.id and bk.match_via = 'google_search'))
    ), kw as (
        select distinct on (bk.business_id)
               bk.business_id, coalesce(f.duplicate_of, f.final_id) as final_id, k.text
        from public.business_keywords bk
        join cand c on c.id = bk.business_id
        join public.keywords k on k.id = bk.keyword_id
        join public.final_categories f on f.final_id = k.final_category_id
        where bk.match_via = 'google_search'
        order by bk.business_id, k.priority desc, bk.found_at nulls last, k.id
    ), df as (
        select distinct on (bk.business_id)
               bk.business_id, coalesce(f.duplicate_of, f.final_id) as final_id, k.text
        from public.business_keywords bk
        join cand c on c.id = bk.business_id
        join public.keywords k on k.id = bk.keyword_id and k.final_category_id is null
        join public.final_categories f on f.final_id = k.default_category_id
        where bk.match_via = 'google_search'
        order by bk.business_id, k.priority desc, bk.found_at nulls last, k.id
    ), gm as (
        select g.gc, m.final_id, m.method
        from (select distinct c.google_category as gc from cand c where coalesce(c.google_category, '') <> '') g
        cross join lateral public.google_category_match(g.gc) m
    ), pick as (
        select c.id, c.final_category_id as old_id, coalesce(c.google_place_key, '') as place_key,
               coalesce(kw.final_id, gm.final_id, df.final_id) as new_id,
               case when kw.final_id is not null then 'auto: search keyword "' || kw.text || '"'
                    when gm.final_id is not null then 'auto: google category "' || c.google_category || '" (' || gm.method || ')'
                    when df.final_id is not null then 'auto: default of keyword "' || df.text || '"'
               end as note
        from cand c
        left join kw on kw.business_id = c.id
        left join df on df.business_id = c.id
        left join gm on gm.gc = c.google_category
    ), todo as (
        select p.*
        from pick p
        where p.new_id is not null
          and (p.old_id is null
               or (p.old_id <> p.new_id
                   and exists (select 1 from public.field_sources fs
                               where fs.business_id = p.id and fs.field = 'final_category_id'
                                 and fs.source = 'google' and fs.is_current
                                 and fs.value = p.old_id and fs.note like 'auto:%')))
    ), upd as (
        update public.businesses b
        set final_category_id = t.new_id
        from todo t
        where b.id = t.id
        returning b.id, t.old_id, t.new_id, t.note, t.place_key
    ), old_fs as (
        update public.field_sources fs
        set is_current = false
        from upd u
        where fs.business_id = u.id and fs.field = 'final_category_id' and fs.is_current and fs.value <> u.new_id
        returning fs.id
    ), new_fs as (
        insert into public.field_sources as f (business_id, field, value, source, source_id, is_current, note)
        select u.id, 'final_category_id', u.new_id, 'google', u.place_key, true, u.note
        from upd u
        on conflict (business_id, field, source, md5(value))
        do update set is_current = true, note = excluded.note, source_id = excluded.source_id, collected_at = now()
        returning f.id
    )
    select jsonb_build_object(
               'set_new', count(*) filter (where u.old_id is null),
               'changed', count(*) filter (where u.old_id is not null),
               'by_keyword', count(*) filter (where u.note like 'auto: search keyword%'),
               'by_google_category', count(*) filter (where u.note like 'auto: google category%'),
               'by_keyword_default', count(*) filter (where u.note like 'auto: default%'))
    into r
    from upd u;

    select r || jsonb_build_object('still_empty', count(*))
    into r
    from public.businesses b
    where b.merged_into_id is null and b.final_category_id is null
      and (coalesce(b.google_category, '') <> ''
           or exists (select 1 from public.business_keywords bk
                      where bk.business_id = b.id and bk.match_via = 'google_search'));
    return r;
end;
$$;

-- 3) review list for /admin/categories: every Google category text, its match and suggestions
create or replace function public.google_category_list()
returns table (google_category text, businesses bigint, no_category bigint, auto_set bigint,
               final_id text, final_name text, method text, suggestions jsonb)
language sql
stable
set search_path = ''
as $$
    with g as (
        select b.google_category as gc, count(*) as n,
               count(*) filter (where b.final_category_id is null) as empty_n
        from public.businesses b
        where b.merged_into_id is null and coalesce(b.google_category, '') <> ''
        group by b.google_category
    )
    select g.gc, g.n, g.empty_n,
           (select count(*)
            from public.businesses b
            join public.field_sources fs
              on fs.business_id = b.id and fs.field = 'final_category_id' and fs.is_current
             and fs.value = b.final_category_id and fs.note like 'auto: google category%'
            where b.google_category = g.gc and b.merged_into_id is null),
           m.final_id, f.name, m.method,
           (select coalesce(jsonb_agg(to_jsonb(s) order by s.rk, s.score desc), '[]'::jsonb)
            from (
                -- the same business already got this category from Overture
                select x.final_id, x.name, 'Overture gave it to ' || x.cnt || ' of these' as why, 1 as rk, x.cnt::real as score
                from (select b.final_category_id as final_id, fc.name, count(*) as cnt
                      from public.businesses b
                      join public.final_categories fc on fc.final_id = b.final_category_id
                      where b.google_category = g.gc and b.merged_into_id is null
                        and not exists (select 1 from public.field_sources fs
                                        where fs.business_id = b.id and fs.field = 'final_category_id'
                                          and fs.is_current and fs.value = b.final_category_id and fs.note like 'auto:%')
                      group by 1, 2
                      order by 3 desc
                      limit 3) x
                union all
                select y.final_id, y.name, 'similar name', 2, y.sim
                from (select fc.final_id, fc.name, extensions.similarity(lower(fc.name), lower(g.gc)) as sim
                      from public.final_categories fc
                      where fc.is_active and fc.duplicate_of is null
                        and extensions.similarity(lower(fc.name), lower(g.gc)) > 0.4
                      order by 3 desc
                      limit 3) y
            ) s)
    from g
    left join lateral public.google_category_match(g.gc) m on true
    left join public.final_categories f on f.final_id = m.final_id
    order by (m.final_id is null) desc, g.n desc, g.gc;
$$;

-- 4) review list: own keywords (no category) that found Google businesses
create or replace function public.google_keyword_list()
returns table (keyword_id bigint, keyword text, default_category_id text, default_name text,
               businesses bigint, no_category bigint, suggestions jsonb)
language sql
stable
set search_path = ''
as $$
    with k as (
        select k.id, k.text, k.default_category_id, count(*) as n,
               count(*) filter (where b.final_category_id is null) as empty_n
        from public.keywords k
        join public.business_keywords bk on bk.keyword_id = k.id and bk.match_via = 'google_search'
        join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
        where k.final_category_id is null
        group by k.id, k.text, k.default_category_id
    )
    select k.id, k.text, k.default_category_id, f.name, k.n, k.empty_n,
           (select coalesce(jsonb_agg(to_jsonb(s) order by s.rk, s.score desc), '[]'::jsonb)
            from (
                select fc.final_id, fc.name, 'in the keyword profile' as why, 1 as rk, (100 - p.ord)::real as score
                from public.keyword_profiles kp
                cross join lateral unnest(kp.final_category_ids) with ordinality as p (fid, ord)
                join public.final_categories fc on fc.final_id = p.fid and fc.is_active and fc.duplicate_of is null
                where kp.keyword_id = k.id
                union all
                select x.final_id, x.name, 'on ' || x.cnt || ' found businesses', 2, x.cnt::real
                from (select b.final_category_id as final_id, fc.name, count(*) as cnt
                      from public.business_keywords bk
                      join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
                      join public.final_categories fc on fc.final_id = b.final_category_id
                      where bk.keyword_id = k.id and bk.match_via = 'google_search'
                      group by 1, 2
                      order by 3 desc
                      limit 3) x
            ) s)
    from k
    left join public.final_categories f on f.final_id = k.default_category_id
    order by k.n desc, k.text;
$$;

-- 5) admin: choose our category for one Google category text, then apply
create or replace function public.set_google_category_map(p_google text, p_final_id text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    g text := nullif(btrim(p_google), '');
begin
    if not public.collect_may_write() then
        raise exception 'set_google_category_map: admins only';
    end if;
    if g is null then
        raise exception 'set_google_category_map: the Google category is empty';
    end if;
    if not exists (select 1 from public.final_categories f
                   where f.final_id = p_final_id and f.is_active and f.duplicate_of is null) then
        raise exception 'set_google_category_map: unknown or inactive category %', p_final_id;
    end if;
    insert into public.category_map (mapping_version, source, source_id, source_category, source_display_name,
                                     final_id, match_type, confidence, reason, decided_by)
    values ('admin', 'google', '', g, g, p_final_id, 'admin', 'user', 'chosen on the Categories page', 'user')
    on conflict (mapping_version, source, source_category, source_id)
    do update set final_id = excluded.final_id, reason = excluded.reason, created_at = now();
    return public.apply_google_categories();
end;
$$;

-- 6) admin: default category for an own keyword, then apply
create or replace function public.set_keyword_default_category(p_keyword_id bigint, p_final_id text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
begin
    if not public.collect_may_write() then
        raise exception 'set_keyword_default_category: admins only';
    end if;
    if not exists (select 1 from public.final_categories f
                   where f.final_id = p_final_id and f.is_active and f.duplicate_of is null) then
        raise exception 'set_keyword_default_category: unknown or inactive category %', p_final_id;
    end if;
    update public.keywords
    set default_category_id = p_final_id
    where id = p_keyword_id and final_category_id is null;
    if not found then
        raise exception 'set_keyword_default_category: keyword % not found, or it has its own category', p_keyword_id;
    end if;
    return public.apply_google_categories();
end;
$$;

-- 7) grants
revoke all on function public.google_category_match(text) from public, anon;
revoke all on function public.apply_google_categories() from public, anon;
revoke all on function public.google_category_list() from public, anon;
revoke all on function public.google_keyword_list() from public, anon;
revoke all on function public.set_google_category_map(text, text) from public, anon;
revoke all on function public.set_keyword_default_category(bigint, text) from public, anon;
grant execute on function public.google_category_match(text) to authenticated, service_role;
grant execute on function public.apply_google_categories() to authenticated, service_role;
grant execute on function public.google_category_list() to authenticated, service_role;
grant execute on function public.google_keyword_list() to authenticated, service_role;
grant execute on function public.set_google_category_map(text, text) to authenticated, service_role;
grant execute on function public.set_keyword_default_category(bigint, text) to authenticated, service_role;

-- 8) fill the empty categories now (only empty ones on the first run), then tell the API about the new functions
select public.apply_google_categories() as category_result;

notify pgrst, 'reload schema';
