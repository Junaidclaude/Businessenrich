-- engine_keywords_3.sql  (PLAN_V2: keywords come from the category file)
--
-- Har active, business-like, non-duplicate final category ek KEYWORD ban jati hai:
--   keywords.text = lower(final_categories.name), keywords.final_category_id = final_id.
-- Sirf INSERT (naye rows). Jo text pehle se hai (jaise 'mental health') woh waisa hi rehta hai.
-- Same naam do categories mein ho to chhota final_id liya jata hai. Dobara chalane par 0 naye rows.

insert into public.keyword_types (code, name)
select 'KEYWORD', 'Keyword' where not exists (select 1 from public.keyword_types where code = 'KEYWORD');

insert into public.keywords (text, kind, final_category_id, priority, is_active)
select distinct on (lower(btrim(fc.name))) lower(btrim(fc.name)), 'KEYWORD', fc.final_id, 2, true
from public.final_categories fc
where fc.is_active
  and fc.is_business_like
  and fc.duplicate_of is null
  and btrim(fc.name) <> ''
  and not exists (select 1 from public.keywords k
                  where k.kind = 'KEYWORD' and lower(k.text) = lower(btrim(fc.name)))
order by lower(btrim(fc.name)), fc.final_id;
