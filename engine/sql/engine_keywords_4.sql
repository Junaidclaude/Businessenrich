-- engine_keywords_4.sql  (PLAN_V2 K3: keyword profiles + Overture rows tagged per keyword)
--
-- Sirf additions (1 naya column, naye functions). Koi DELETE nahi: profile badalne par purane Overture tags
-- is_current = false ho jaate hain (UPDATE), delete nahi hote.
--
--  1. business_keywords.is_current  (default true; sirf overture_category / overture_name tags par badalta hai)
--  2. engine_expand_categories(ids)   : category + uske neeche ki sab categories (+ jo inke duplicate hain)
--  3. engine_keyword_profile(kw)      : profile row, ya default (keyword ki apni category, expanded)
--  4. engine_keyword_matches(...)     : kaun se Overture / both rows match karte hain (category ya name word)
--  5. engine_keyword_preview(...)     : counts + 12 sample names (save se pehle dikhane ke liye)
--  6. engine_tag_overture(kw)         : tags likhta hai (insert / reactivate / deactivate) + per-location counts
--  7. engine_refresh_keyword_overture : keyword_location_stats.overture_rows (Google ne jo nahi dhundhe)
--  8. engine_save_keyword_profile(...) : admin-only (web), profile save + tag
--  9. keyword_summary view            : Keywords page ki list (tasks + tags per keyword)

alter table public.business_keywords add column if not exists is_current boolean not null default true;
create index if not exists business_keywords_keyword_current on public.business_keywords (keyword_id, match_via)
    where is_current;

-- 2 ---------------------------------------------------------------------------------------------------------
create or replace function public.engine_expand_categories(p_ids text[])
returns text[]
language sql stable
set search_path = ''
as $$
    with base as (
        select fc.* from public.final_categories fc where fc.final_id = any (coalesce(p_ids, '{}'))
    ), kids as (
        select fc.final_id from public.final_categories fc join base b on
              (b.origin = 'google_base' and b.google_level = 'primary'
                 and fc.origin = 'google_base' and fc.google_primary = b.name)
           or (b.origin = 'google_base' and b.google_level = 'subcategory'
                 and fc.origin = 'google_base' and fc.google_primary = b.google_primary
                 and fc.google_subcategory = b.name)
           or (b.origin <> 'google_base' and b.overture_hierarchy <> ''
                 and fc.overture_hierarchy like b.overture_hierarchy || ' > %')
        union select final_id from base
    )
    select coalesce(array_agg(distinct x order by x), '{}') from (
        select final_id as x from kids
        union select fc.final_id from public.final_categories fc where fc.duplicate_of in (select final_id from kids)
    ) a;
$$;

-- 3 ---------------------------------------------------------------------------------------------------------
create or replace function public.engine_keyword_profile(p_keyword_id bigint)
returns table (has_profile boolean, final_category_ids text[], name_words text[], exclude_words text[], note text)
language sql stable
set search_path = ''
as $$
    select (p.keyword_id is not null),
           case when p.keyword_id is not null then p.final_category_ids
                when k.final_category_id is not null then array[k.final_category_id]
                else '{}'::text[] end,
           coalesce(p.name_words, '{}'), coalesce(p.exclude_words, '{}'), coalesce(p.note, '')
    from public.keywords k
    left join public.keyword_profiles p on p.keyword_id = k.id
    where k.id = p_keyword_id;
$$;

-- 4 ---------------------------------------------------------------------------------------------------------
-- words: lower case letters / digits / spaces only (cleaned on save), matched at the START of a word
create or replace function public.engine_keyword_matches(p_cats text[], p_words text[], p_excl text[])
returns table (business_id bigint, via text)
language sql stable
set search_path = ''
as $$
    with c as (select public.engine_expand_categories(p_cats) as cats,
                      coalesce((select '\m(' || string_agg(w, '|') || ')' from unnest(p_words) w where w <> ''), '') as re,
                      coalesce((select '\m(' || string_agg(w, '|') || ')' from unnest(p_excl) w where w <> ''), '') as ex)
    select b.id, case when b.final_category_id = any (c.cats) then 'overture_category' else 'overture_name' end
    from public.businesses b, c
    where b.merged_into_id is null
      and b.source in ('overture', 'both')
      and (b.final_category_id = any (c.cats) or (c.re <> '' and b.name ~* c.re))
      and (c.ex = '' or b.name !~* c.ex);
$$;

-- 5 ---------------------------------------------------------------------------------------------------------
create or replace function public.engine_keyword_preview(p_cats text[], p_words text[], p_excl text[])
returns jsonb
language sql stable
security invoker
set search_path = ''
as $$
    with m as (select * from public.engine_keyword_matches(p_cats, p_words, p_excl)),
         s as (select b.name, b.suburb, b.state, m.via from m join public.businesses b on b.id = m.business_id
               order by md5(b.id::text) limit 12)
    select jsonb_build_object(
        'categories', (select count(*) from unnest(public.engine_expand_categories(p_cats))),
        'by_category', (select count(*) from m where via = 'overture_category'),
        'by_name', (select count(*) from m where via = 'overture_name'),
        'total', (select count(*) from m),
        'sample', coalesce((select jsonb_agg(to_jsonb(s)) from s), '[]'));
$$;

-- 7 ---------------------------------------------------------------------------------------------------------
create or replace function public.engine_refresh_keyword_overture(p_keyword_id bigint)
returns integer
language sql
set search_path = ''
as $$
    with agg as (
        select b.location_id, count(*)::integer as n
        from public.business_keywords bk
        join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
        where bk.keyword_id = p_keyword_id and bk.is_current
          and bk.match_via in ('overture_category', 'overture_name') and b.location_id is not null
        group by b.location_id
    ), up as (
        insert into public.keyword_location_stats as s (keyword_id, location_id, overture_rows, updated_at)
        select p_keyword_id, a.location_id, a.n, now() from agg a
        on conflict (keyword_id, location_id) do update set overture_rows = excluded.overture_rows, updated_at = now()
            where s.overture_rows is distinct from excluded.overture_rows
        returning 1
    ), zero as (
        update public.keyword_location_stats s set overture_rows = 0, updated_at = now()
         where s.keyword_id = p_keyword_id and coalesce(s.overture_rows, 0) <> 0
           and not exists (select 1 from agg a where a.location_id = s.location_id)
        returning 1
    )
    select ((select count(*) from up) + (select count(*) from zero))::integer;
$$;

-- 6 ---------------------------------------------------------------------------------------------------------
create or replace function public.engine_tag_overture(p_keyword_id bigint)
returns jsonb
language plpgsql
set search_path = ''
as $$
declare
    v public.keywords%rowtype;
    p record;
    v_n integer; v_add integer; v_on integer; v_off integer; v_loc integer;
begin
    select * into v from public.keywords where id = p_keyword_id and kind = 'KEYWORD';
    if not found then raise exception 'keyword % not found', p_keyword_id; end if;
    if pg_database_size(current_database()) >= 400 * 1024 * 1024 then
        raise exception 'database is at the 400 MB limit: nothing tagged';
    end if;
    select * into p from public.engine_keyword_profile(p_keyword_id);

    with m as materialized (
        select * from public.engine_keyword_matches(p.final_category_ids, p.name_words, p.exclude_words)
    ), off as (            -- overture tags that no longer match: switched off (never deleted)
        update public.business_keywords bk set is_current = false
         where bk.keyword_id = p_keyword_id and bk.is_current
           and bk.match_via in ('overture_category', 'overture_name')
           and not exists (select 1 from m where m.business_id = bk.business_id)
        returning 1
    ), back as (           -- switched on again / via changed (google_search tags are never touched)
        update public.business_keywords bk set is_current = true, match_via = m.via
          from m
         where bk.keyword_id = p_keyword_id and bk.business_id = m.business_id
           and bk.match_via in ('overture_category', 'overture_name')
           and (not bk.is_current or bk.match_via <> m.via)
        returning 1
    ), ins as (
        insert into public.business_keywords (business_id, keyword_id, match_via)
        select m.business_id, p_keyword_id, m.via from m
        on conflict (business_id, keyword_id) do nothing
        returning 1
    )
    select (select count(*) from m), (select count(*) from ins), (select count(*) from back), (select count(*) from off)
      into v_n, v_add, v_on, v_off;

    v_loc := public.engine_refresh_keyword_overture(p_keyword_id);
    return jsonb_build_object('keyword', v.text, 'matches', v_n,
                              'added', v_add, 'changed', v_on, 'switched_off', v_off, 'locations_updated', v_loc);
end
$$;

-- 8 ---------------------------------------------------------------------------------------------------------
create or replace function public.engine_save_keyword_profile(
    p_keyword_id bigint, p_cats text[], p_words text[], p_excl text[], p_note text default '')
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_cats text[]; v_words text[]; v_excl text[];
begin
    if not public.is_admin() then raise exception 'only admins can change keyword profiles'; end if;
    if not exists (select 1 from public.keywords where id = p_keyword_id and kind = 'KEYWORD') then
        raise exception 'keyword % not found', p_keyword_id;
    end if;
    select coalesce(array_agg(distinct c), '{}') into v_cats
      from unnest(coalesce(p_cats, '{}')) c where c in (select final_id from public.final_categories);
    select coalesce(array_agg(distinct w), '{}') into v_words from (
        select btrim(regexp_replace(lower(x), '[^a-z0-9 ]+', ' ', 'g')) w from unnest(coalesce(p_words, '{}')) x) a
     where length(w) between 3 and 40;
    select coalesce(array_agg(distinct w), '{}') into v_excl from (
        select btrim(regexp_replace(lower(x), '[^a-z0-9 ]+', ' ', 'g')) w from unnest(coalesce(p_excl, '{}')) x) a
     where length(w) between 3 and 40;
    if cardinality(v_cats) > 200 or cardinality(v_words) > 30 or cardinality(v_excl) > 30 then
        raise exception 'too many categories / words';
    end if;
    insert into public.keyword_profiles (keyword_id, final_category_ids, name_words, exclude_words, note, updated_at)
    values (p_keyword_id, v_cats, v_words, v_excl, left(coalesce(p_note, ''), 500), now())
    on conflict (keyword_id) do update set final_category_ids = excluded.final_category_ids,
        name_words = excluded.name_words, exclude_words = excluded.exclude_words, note = excluded.note,
        updated_at = now();
    return public.engine_tag_overture(p_keyword_id);
end
$$;

-- 9 ---------------------------------------------------------------------------------------------------------
create or replace view public.keyword_summary with (security_invoker = true) as
select k.id as keyword_id, k.text as keyword, k.final_category_id, k.priority, k.is_active,
       (kp.keyword_id is not null) as has_profile,
       coalesce(t.done, 0) as google_done, coalesce(t.covered, 0) as google_covered, coalesce(t.failed, 0) as google_failed,
       t.last_done_at,
       coalesce(bk.google_rows, 0) as google_rows, coalesce(bk.overture_rows, 0) as overture_rows
from public.keywords k
left join public.keyword_profiles kp on kp.keyword_id = k.id
left join (select keyword_id, count(*) filter (where status = 'done') as done,
                  count(*) filter (where status = 'covered') as covered,
                  count(*) filter (where status = 'failed') as failed, max(finished_at) as last_done_at
           from public.tasks group by keyword_id) t on t.keyword_id = k.id
left join (select keyword_id, count(*) filter (where match_via = 'google_search') as google_rows,
                  count(*) filter (where match_via <> 'google_search' and is_current) as overture_rows
           from public.business_keywords group by keyword_id) bk on bk.keyword_id = k.id
where k.kind = 'KEYWORD';

revoke all on public.keyword_summary from anon;
grant select on public.keyword_summary to authenticated;

-- rights: read helpers for logged-in users; writing only via the admin function or the engine (service_role)
revoke all on function public.engine_expand_categories(text[]) from public, anon;
revoke all on function public.engine_keyword_profile(bigint) from public, anon;
revoke all on function public.engine_keyword_matches(text[], text[], text[]) from public, anon;
revoke all on function public.engine_keyword_preview(text[], text[], text[]) from public, anon;
grant execute on function public.engine_expand_categories(text[]) to authenticated, service_role;
grant execute on function public.engine_keyword_profile(bigint) to authenticated, service_role;
grant execute on function public.engine_keyword_matches(text[], text[], text[]) to authenticated, service_role;
grant execute on function public.engine_keyword_preview(text[], text[], text[]) to authenticated, service_role;
revoke all on function public.engine_tag_overture(bigint) from public, anon, authenticated;
revoke all on function public.engine_refresh_keyword_overture(bigint) from public, anon, authenticated;
grant execute on function public.engine_tag_overture(bigint) to service_role;
grant execute on function public.engine_refresh_keyword_overture(bigint) to service_role;
revoke all on function public.engine_save_keyword_profile(bigint, text[], text[], text[], text) from public, anon;
grant execute on function public.engine_save_keyword_profile(bigint, text[], text[], text[], text) to authenticated;

notify pgrst, 'reload schema';
