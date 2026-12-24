-- category_list_3.sql : Categories + Keywords admin pages switch to YOUR category list (category_items).
-- ADDITIONS ONLY: new columns, 2 new tables, 1 view, new *_2 functions. Nothing is dropped or deleted.
-- Old things stay as they are (final_category_id, final_categories, category_map, old functions).
-- One existing function body is replaced: engine_tag_overture (same name + arguments; it now uses the new list).
--    Its old code is saved first in _archive/backups_2026-12-22/functions_before_category_list_3_<time>.sql
--
--  1 keywords.category_item_id        each keyword -> one of your subcategories (filled by keyword_switch.py)
--  2 keyword_profiles.item_ids         profile categories in YOUR list (C## = a whole Business Category, G/O#### = one)
--  3 category_google_map               admin choice: this Google category text = this subcategory (your choice wins)
--  4 category_change_log               every business / keyword changed from the web: value before + after (undo)
--  5 google_category_items (view)      Categories page: each Google text, businesses, how many without subcategory
--  6 keyword_google_items (view)       Categories page: own search words that found Google businesses
--  7 set_google_category_item(...)     admin: Google text -> subcategory, businesses updated at once (logged)
--  8 set_keyword_item(...)             admin: keyword -> subcategory; its Google businesses WITHOUT one get it (logged)
--  9 add_category_item(...)            admin: new subcategory in a Business Category (+ its keyword), next G#### id
-- 10 engine_expand_items / engine_keyword_profile_2 / engine_keyword_matches_2 / engine_keyword_preview_2
-- 11 engine_tag_overture (body replaced: new list) + engine_save_keyword_profile_2 (admin)
-- 12 keyword_summary view: 4 columns added at the end (category_item_id, subcategory, group_id, business_category)

-- 1 ---------------------------------------------------------------------------------------------------------------
alter table public.keywords add column if not exists category_item_id text references public.category_items (id);
create index if not exists keywords_category_item on public.keywords (category_item_id);

-- 2 ---------------------------------------------------------------------------------------------------------------
alter table public.keyword_profiles add column if not exists item_ids text[];   -- null = not set in the new list yet

-- 3 ---------------------------------------------------------------------------------------------------------------
create table if not exists public.category_google_map (
    google_category text primary key,                    -- lower(btrim(text)), same as the view's text_key
    item_id         text not null references public.category_items (id),
    set_by          uuid default auth.uid(),
    set_at          timestamptz not null default now()
);
alter table public.category_google_map enable row level security;
do $$ begin
    if not exists (select 1 from pg_policies where tablename = 'category_google_map' and policyname = 'category_google_map_read') then
        create policy category_google_map_read on public.category_google_map for select to authenticated using (true);
    end if;
end $$;
revoke all on public.category_google_map from anon;
grant select on public.category_google_map to authenticated;

-- 4 ---------------------------------------------------------------------------------------------------------------
create table if not exists public.category_change_log (
    id          bigint generated always as identity primary key,
    at          timestamptz not null default now(),
    by_user     uuid default auth.uid(),
    what        text not null,                           -- 'google text' | 'keyword' | 'keyword default'
    detail      text not null default '',
    business_id bigint,
    keyword_id  bigint,
    before_item text,
    after_item  text
);
alter table public.category_change_log enable row level security;
do $$ begin
    if not exists (select 1 from pg_policies where tablename = 'category_change_log' and policyname = 'category_change_log_read') then
        create policy category_change_log_read on public.category_change_log for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.category_change_log from anon;
grant select on public.category_change_log to authenticated;

-- 5 ---------------------------------------------------------------------------------------------------------------
create or replace view public.google_category_items with (security_invoker = true) as
select min(b.google_category)                                     as google_category,
       lower(btrim(b.google_category))                            as text_key,
       count(*)::integer                                          as businesses,
       count(*) filter (where b.category_item_id is null)::integer as no_category,
       mode() within group (order by b.category_item_id)          as item_id,      -- most common subcategory now
       count(distinct b.category_item_id)::integer                as items,
       m.item_id                                                  as chosen_item_id
from public.businesses b
left join public.category_google_map m on m.google_category = lower(btrim(b.google_category))
where b.merged_into_id is null and btrim(coalesce(b.google_category, '')) <> ''
group by lower(btrim(b.google_category)), m.item_id;
revoke all on public.google_category_items from anon;
grant select on public.google_category_items to authenticated;

-- 6 ---------------------------------------------------------------------------------------------------------------
create or replace view public.keyword_google_items with (security_invoker = true) as
select k.id as keyword_id, k.text as keyword, k.category_item_id,
       count(*)::integer                                          as businesses,
       count(*) filter (where b.category_item_id is null)::integer as no_category
from public.keywords k
join public.business_keywords bk on bk.keyword_id = k.id and bk.match_via = 'google_search'
join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
where k.kind = 'KEYWORD'
group by k.id;
revoke all on public.keyword_google_items from anon;
grant select on public.keyword_google_items to authenticated;

-- 7 ---------------------------------------------------------------------------------------------------------------
create or replace function public.set_google_category_item(p_google text, p_item text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_key text := lower(btrim(coalesce(p_google, '')));
    v_n integer;
begin
    if not public.is_admin() then raise exception 'only admins can change categories'; end if;
    if v_key = '' then raise exception 'empty Google category'; end if;
    if not exists (select 1 from public.category_items where id = p_item) then raise exception 'subcategory % not found', p_item; end if;
    if pg_database_size(current_database()) >= 400 * 1024 * 1024 then raise exception 'database is at the 400 MB limit: nothing changed'; end if;
    insert into public.category_google_map (google_category, item_id) values (v_key, p_item)
    on conflict (google_category) do update set item_id = excluded.item_id, set_by = auth.uid(), set_at = now();
    with t as (
        select b.id, b.category_item_id as before_item from public.businesses b
        where b.merged_into_id is null and lower(btrim(b.google_category)) = v_key
          and b.category_item_id is distinct from p_item
        for update
    ), lg as (
        insert into public.category_change_log (what, detail, business_id, before_item, after_item)
        select 'google text', v_key, t.id, t.before_item, p_item from t
    ), up as (
        update public.businesses b set category_item_id = p_item from t where b.id = t.id returning 1
    )
    select count(*) into v_n from up;
    return jsonb_build_object('changed', v_n);
end
$$;

-- 8 ---------------------------------------------------------------------------------------------------------------
create or replace function public.set_keyword_item(p_keyword_id bigint, p_item text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_before text;
    v_n integer;
begin
    if not public.is_admin() then raise exception 'only admins can change categories'; end if;
    if not exists (select 1 from public.category_items where id = p_item) then raise exception 'subcategory % not found', p_item; end if;
    select category_item_id into v_before from public.keywords where id = p_keyword_id and kind = 'KEYWORD' for update;
    if not found then raise exception 'keyword % not found', p_keyword_id; end if;
    if pg_database_size(current_database()) >= 400 * 1024 * 1024 then raise exception 'database is at the 400 MB limit: nothing changed'; end if;
    if v_before is distinct from p_item then
        insert into public.category_change_log (what, keyword_id, before_item, after_item)
        values ('keyword', p_keyword_id, v_before, p_item);
        update public.keywords set category_item_id = p_item where id = p_keyword_id;
    end if;
    -- businesses this keyword found on Google that still have NO subcategory get it (others are never changed)
    with t as (
        select b.id from public.businesses b
        join public.business_keywords bk on bk.business_id = b.id and bk.keyword_id = p_keyword_id and bk.match_via = 'google_search'
        where b.merged_into_id is null and b.category_item_id is null
        for update of b
    ), lg as (
        insert into public.category_change_log (what, keyword_id, business_id, before_item, after_item)
        select 'keyword default', p_keyword_id, t.id, null, p_item from t
    ), up as (
        update public.businesses b set category_item_id = p_item from t where b.id = t.id returning 1
    )
    select count(*) into v_n from up;
    return jsonb_build_object('changed', v_n);
end
$$;

-- 9 ---------------------------------------------------------------------------------------------------------------
create or replace function public.add_category_item(p_group text, p_name text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_name text := btrim(regexp_replace(coalesce(p_name, ''), '\s+', ' ', 'g'));
    v_id text;
    v_have text;
begin
    if not public.is_admin() then raise exception 'only admins can add subcategories'; end if;
    if length(v_name) < 2 or length(v_name) > 80 then raise exception 'name must be 2-80 letters'; end if;
    if not exists (select 1 from public.category_groups where id = p_group) then raise exception 'Business Category % not found', p_group; end if;
    select id into v_have from public.category_items where group_id = p_group and lower(name) = lower(v_name) limit 1;
    if v_have is not null then return jsonb_build_object('id', v_have, 'existed', true); end if;
    perform pg_advisory_xact_lock(hashtext('add_category_item'));
    select 'G' || lpad((coalesce(max(substr(id, 2)::integer), 0) + 1)::text, 4, '0') into v_id
      from public.category_items where id like 'G%';
    insert into public.category_items (id, group_id, name, source, note, sort)
    values (v_id, p_group, v_name, 'google', 'added on the Categories page ' || to_char(now(), 'YYYY-MM-DD'),
            (select coalesce(max(sort), 0) + 1 from public.category_items));
    insert into public.category_keywords (item_id, keyword, source, sort)
    values (v_id, v_name, 'google', (select coalesce(max(sort), 0) + 1 from public.category_keywords))
    on conflict (item_id, lower(keyword)) do nothing;
    return jsonb_build_object('id', v_id, 'existed', false);
end
$$;

-- 10 --------------------------------------------------------------------------------------------------------------
create or replace function public.engine_expand_items(p_ids text[])
returns text[]
language sql stable
set search_path = ''
as $$
    select coalesce(array_agg(distinct i.id order by i.id), '{}')
    from public.category_items i
    where i.id = any (coalesce(p_ids, '{}')) or i.group_id = any (coalesce(p_ids, '{}'));
$$;

create or replace function public.engine_keyword_profile_2(p_keyword_id bigint)
returns table (has_profile boolean, item_ids text[], name_words text[], exclude_words text[], note text)
language sql stable
set search_path = ''
as $$
    select (p.keyword_id is not null),
           coalesce(p.item_ids, case when k.category_item_id is not null then array[k.category_item_id] else '{}'::text[] end),
           coalesce(p.name_words, '{}'), coalesce(p.exclude_words, '{}'), coalesce(p.note, '')
    from public.keywords k
    left join public.keyword_profiles p on p.keyword_id = k.id
    where k.id = p_keyword_id;
$$;

create or replace function public.engine_keyword_matches_2(p_items text[], p_words text[], p_excl text[])
returns table (business_id bigint, via text)
language sql stable
set search_path = ''
as $$
    with c as materialized (select public.engine_expand_items(p_items) as items,
                      coalesce((select '\m(' || string_agg(w, '|') || ')' from unnest(p_words) w where w <> ''), '') as re,
                      coalesce((select '\m(' || string_agg(w, '|') || ')' from unnest(p_excl) w where w <> ''), '') as ex)
    select b.id, case when b.category_item_id = any (c.items) then 'overture_category' else 'overture_name' end
    from public.businesses b, c
    where b.merged_into_id is null
      and b.source in ('overture', 'both')
      and (b.category_item_id = any (c.items) or (c.re <> '' and b.name ~* c.re))
      and (c.ex = '' or b.name !~* c.ex);
$$;

create or replace function public.engine_keyword_preview_2(p_items text[], p_words text[], p_excl text[])
returns jsonb
language sql stable
security invoker
set search_path = ''
as $$
    with m as (select * from public.engine_keyword_matches_2(p_items, p_words, p_excl)),
         s as (select b.name, b.suburb, b.state, m.via from m join public.businesses b on b.id = m.business_id
               order by md5(b.id::text) limit 12)
    select jsonb_build_object(
        'categories', (select count(*) from unnest(public.engine_expand_items(p_items))),
        'by_category', (select count(*) from m where via = 'overture_category'),
        'by_name', (select count(*) from m where via = 'overture_name'),
        'total', (select count(*) from m),
        'sample', coalesce((select jsonb_agg(to_jsonb(s)) from s), '[]'));
$$;

-- 11 --------------------------------------------------------------------------------------------------------------
-- same as engine_keywords_4.sql, only the profile + matches now come from YOUR list (*_2)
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
    select * into p from public.engine_keyword_profile_2(p_keyword_id);

    with m as materialized (
        select * from public.engine_keyword_matches_2(p.item_ids, p.name_words, p.exclude_words)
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

create or replace function public.engine_save_keyword_profile_2(
    p_keyword_id bigint, p_items text[], p_words text[], p_excl text[], p_note text default '')
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_items text[]; v_words text[]; v_excl text[];
begin
    if not public.is_admin() then raise exception 'only admins can change keyword profiles'; end if;
    if not exists (select 1 from public.keywords where id = p_keyword_id and kind = 'KEYWORD') then
        raise exception 'keyword % not found', p_keyword_id;
    end if;
    select coalesce(array_agg(distinct c), '{}') into v_items
      from unnest(coalesce(p_items, '{}')) c
     where c in (select id from public.category_items) or c in (select id from public.category_groups);
    select coalesce(array_agg(distinct w), '{}') into v_words from (
        select btrim(regexp_replace(lower(x), '[^a-z0-9 ]+', ' ', 'g')) w from unnest(coalesce(p_words, '{}')) x) a
     where length(w) between 3 and 40;
    select coalesce(array_agg(distinct w), '{}') into v_excl from (
        select btrim(regexp_replace(lower(x), '[^a-z0-9 ]+', ' ', 'g')) w from unnest(coalesce(p_excl, '{}')) x) a
     where length(w) between 3 and 40;
    if cardinality(v_items) > 200 or cardinality(v_words) > 30 or cardinality(v_excl) > 30 then
        raise exception 'too many categories / words';
    end if;
    insert into public.keyword_profiles (keyword_id, item_ids, name_words, exclude_words, note, updated_at)
    values (p_keyword_id, v_items, v_words, v_excl, left(coalesce(p_note, ''), 500), now())
    on conflict (keyword_id) do update set item_ids = excluded.item_ids,      -- final_category_ids (old) stays
        name_words = excluded.name_words, exclude_words = excluded.exclude_words, note = excluded.note,
        updated_at = now();
    return public.engine_tag_overture(p_keyword_id);
end
$$;

-- 12 --------------------------------------------------------------------------------------------------------------
-- same columns as before, 4 new ones at the end
create or replace view public.keyword_summary with (security_invoker = true) as
select k.id as keyword_id, k.text as keyword, k.final_category_id, k.priority, k.is_active,
       (kp.keyword_id is not null) as has_profile,
       coalesce(t.done, 0) as google_done, coalesce(t.covered, 0) as google_covered, coalesce(t.failed, 0) as google_failed,
       t.last_done_at,
       coalesce(bk.google_rows, 0) as google_rows, coalesce(bk.overture_rows, 0) as overture_rows,
       k.category_item_id, ci.name as subcategory, ci.group_id, cg.name as business_category
from public.keywords k
left join public.keyword_profiles kp on kp.keyword_id = k.id
left join public.category_items ci on ci.id = k.category_item_id
left join public.category_groups cg on cg.id = ci.group_id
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

-- rights --------------------------------------------------------------------------------------------------------------
revoke all on function public.set_google_category_item(text, text) from public, anon;
revoke all on function public.set_keyword_item(bigint, text) from public, anon;
revoke all on function public.add_category_item(text, text) from public, anon;
grant execute on function public.set_google_category_item(text, text) to authenticated;
grant execute on function public.set_keyword_item(bigint, text) to authenticated;
grant execute on function public.add_category_item(text, text) to authenticated;
revoke all on function public.engine_expand_items(text[]) from public, anon;
revoke all on function public.engine_keyword_profile_2(bigint) from public, anon;
revoke all on function public.engine_keyword_matches_2(text[], text[], text[]) from public, anon;
revoke all on function public.engine_keyword_preview_2(text[], text[], text[]) from public, anon;
grant execute on function public.engine_expand_items(text[]) to authenticated, service_role;
grant execute on function public.engine_keyword_profile_2(bigint) to authenticated, service_role;
grant execute on function public.engine_keyword_matches_2(text[], text[], text[]) to authenticated, service_role;
grant execute on function public.engine_keyword_preview_2(text[], text[], text[]) to authenticated, service_role;
revoke all on function public.engine_tag_overture(bigint) from public, anon, authenticated;
grant execute on function public.engine_tag_overture(bigint) to service_role;
revoke all on function public.engine_save_keyword_profile_2(bigint, text[], text[], text[], text) from public, anon;
grant execute on function public.engine_save_keyword_profile_2(bigint, text[], text[], text[], text) to authenticated;

notify pgrst, 'reload schema';
