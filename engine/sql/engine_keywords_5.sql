-- engine_keywords_5.sql  (fix for engine_keywords_4.sql)
-- engine_keyword_matches: the category list is computed ONCE (materialized). Before, Postgres inlined it and
-- ran engine_expand_categories for every business row (statement timeout). Same result, only faster.

-- 4 ---------------------------------------------------------------------------------------------------------
-- words: lower case letters / digits / spaces only (cleaned on save), matched at the START of a word
create or replace function public.engine_keyword_matches(p_cats text[], p_words text[], p_excl text[])
returns table (business_id bigint, via text)
language sql stable
set search_path = ''
as $$
    with c as materialized (select public.engine_expand_categories(p_cats) as cats,
                      coalesce((select '\m(' || string_agg(w, '|') || ')' from unnest(p_words) w where w <> ''), '') as re,
                      coalesce((select '\m(' || string_agg(w, '|') || ')' from unnest(p_excl) w where w <> ''), '') as ex)
    select b.id, case when b.final_category_id = any (c.cats) then 'overture_category' else 'overture_name' end
    from public.businesses b, c
    where b.merged_into_id is null
      and b.source in ('overture', 'both')
      and (b.final_category_id = any (c.cats) or (c.re <> '' and b.name ~* c.re))
      and (c.ex = '' or b.name !~* c.ex);
$$;

notify pgrst, 'reload schema';
