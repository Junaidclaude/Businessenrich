-- category_keyword_1.sql (2026-12-25): a keyword is the 3rd level of YOUR category list
-- (Business Category > Subcategory > Keyword). A business found on Google gets the subcategory of the search keyword
-- (engine/category_switch.py); Google's own category text is only kept as a tag (businesses.google_category).
--
--   1. add_category_group(name)        a new Business Category (next C number); same name = the existing one
--   2. add_list_keyword(text, item, group, new_group, new_item)
--                                      a search keyword UNDER a subcategory, in one step: an existing subcategory
--                                      (item), or a new subcategory (new_item) in an existing (group) or a new
--                                      Business Category (new_group). Fills keywords.category_item_id + a row in
--                                      category_keywords. A keyword already in ANOTHER subcategory is refused.
--   3. "mental health" (keyword 2, own keyword without a subcategory) -> O0722 Behavioral or Mental Health Clinic
--      (keywords.category_item_id + category_keywords row), logged in category_change_log.
-- Admin only (is_admin()), logged. Add-only, safe to run twice. No DROP / DELETE.

-- 1 ---------------------------------------------------------------------------------------------------------------
create or replace function public.add_category_group(p_name text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_name text := btrim(regexp_replace(coalesce(p_name, ''), '\s+', ' ', 'g'));
    v_have text;
    v_n integer;
    v_id text;
begin
    if not public.is_admin() then raise exception 'only admins can add Business Categories'; end if;
    if length(v_name) < 2 or length(v_name) > 80 then raise exception 'name must be 2-80 letters'; end if;
    select id into v_have from public.category_groups where lower(name) = lower(v_name) limit 1;
    if v_have is not null then return jsonb_build_object('id', v_have, 'existed', true); end if;
    perform pg_advisory_xact_lock(hashtext('add_category_group'));
    select coalesce(max(substr(id, 2)::integer), 0) + 1 into v_n from public.category_groups;
    if v_n > 999 then raise exception 'no Business Category number left'; end if;
    v_id := 'C' || case when v_n < 100 then lpad(v_n::text, 2, '0') else v_n::text end;
    insert into public.category_groups (id, name, source, sort)
    values (v_id, v_name, 'google', (select coalesce(max(sort), 0) + 1 from public.category_groups));
    insert into public.category_change_log (what, detail, after_item) values ('new business category', v_name, v_id);
    return jsonb_build_object('id', v_id, 'existed', false);
end
$$;

-- 2 ---------------------------------------------------------------------------------------------------------------
create or replace function public.add_list_keyword(p_text text, p_item text default null, p_group text default null,
                                                   p_new_group text default null, p_new_item text default null)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_text text := lower(btrim(regexp_replace(coalesce(p_text, ''), '\s+', ' ', 'g')));
    v_group text := nullif(btrim(coalesce(p_group, '')), '');
    v_item text := nullif(btrim(coalesce(p_item, '')), '');
    v_kw bigint;
    v_before text;
begin
    if not public.is_admin() then raise exception 'only admins can add keywords'; end if;
    if v_text = '' or length(v_text) > 80 then raise exception 'keyword must be 1-80 characters'; end if;
    if pg_database_size(current_database()) >= 400 * 1024 * 1024 then
        raise exception 'database is at the 400 MB limit: nothing changed';
    end if;
    if v_item is null then                                     -- a new subcategory (in an existing or new category)
        if coalesce(btrim(p_new_item), '') = '' then raise exception 'pick a subcategory or type a new one'; end if;
        if coalesce(btrim(p_new_group), '') <> '' then
            v_group := public.add_category_group(p_new_group) ->> 'id';
        end if;
        if v_group is null then raise exception 'pick a Business Category or type a new one'; end if;
        v_item := public.add_category_item(v_group, p_new_item) ->> 'id';
    elsif not exists (select 1 from public.category_items where id = v_item) then
        raise exception 'subcategory % not found', v_item;
    end if;

    v_kw := public.engine_keyword_id(v_text);
    select category_item_id into v_before from public.keywords where id = v_kw for update;
    if v_before is not null and v_before <> v_item then
        raise exception 'keyword "%" is already in subcategory % (%): change it there, not here', v_text, v_before,
            (select name from public.category_items where id = v_before);
    end if;
    if v_before is null then
        update public.keywords set category_item_id = v_item, is_active = true where id = v_kw;
        insert into public.category_change_log (what, keyword_id, before_item, after_item, detail)
        values ('keyword', v_kw, null, v_item, 'added under the subcategory on the Keywords page');
    end if;
    insert into public.category_keywords (item_id, keyword, source, sort)
    values (v_item, v_text, 'google', (select coalesce(max(sort), 0) + 1 from public.category_keywords))
    on conflict (item_id, lower(keyword)) do nothing;
    return jsonb_build_object('keyword_id', v_kw, 'item', v_item,
                              'group', (select group_id from public.category_items where id = v_item),
                              'existed', v_before is not null);
end
$$;

revoke all on function public.add_category_group(text) from public, anon;
revoke all on function public.add_list_keyword(text, text, text, text, text) from public, anon;
grant execute on function public.add_category_group(text) to authenticated;
grant execute on function public.add_list_keyword(text, text, text, text, text) to authenticated;

-- 3 ---------------------------------------------------------------------------------------------------------------
do $$
begin
    if exists (select 1 from public.keywords where id = 2 and text = 'mental health' and category_item_id is null)
       and exists (select 1 from public.category_items where id = 'O0722') then
        insert into public.category_change_log (what, keyword_id, before_item, after_item, detail)
        values ('keyword', 2, null, 'O0722', 'category_keyword_1.sql: mental health -> Behavioral or Mental Health Clinic');
        update public.keywords set category_item_id = 'O0722' where id = 2;
    end if;
end $$;
insert into public.category_keywords (item_id, keyword, source, sort)
select 'O0722', 'mental health', 'google', coalesce(max(sort), 0) + 1 from public.category_keywords
on conflict (item_id, lower(keyword)) do nothing;

notify pgrst, 'reload schema';
