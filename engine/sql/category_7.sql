-- category_7.sql : 4 Google names that were listed twice become ONE category each
-- Add-only, safe to run twice. Nothing is deleted. Backups: engine/state/backup/*_before_category_7.csv
--
-- The Google category file has these names twice (once as a Sub, once as a category). The keyword text is unique,
-- so only one copy had a keyword and the tree showed the name twice. The copy WITH the keyword is kept:
--
--   kept (has the keyword)           merged copy (gets duplicate_of = kept)      businesses moved
--   G1960 Florist (Sub)              G1961 Florist (under Florist)               26 (Overture)
--   G1005 Legal Services (Sub)       G1041 Legal services (under Legal Services) 47 (Overture)
--   G0107 Chauffeur service (Sub)    G0160 Chauffeur service (under Maintenance)  0
--   G1979 Natural goods store        G2153 Natural goods store (Sub, nothing under it) 0
--
-- duplicate_of is the existing way to hide a copy (19 Google copies already use it): every page and function
-- reads only categories with duplicate_of null, and google_category_match already follows duplicate_of.
-- The same change is made in data/categories/category_mapping_4.csv (match_type 'duplicate'), so a reload keeps it.

-- 1) mark the 4 copies
update public.final_categories c
set duplicate_of = v.keep
from (values ('G1961', 'G1960'), ('G1041', 'G1005'), ('G0160', 'G0107'), ('G2153', 'G1979')) as v(dup, keep)
where c.final_id = v.dup
  and c.duplicate_of is distinct from v.keep;

-- 2) mappings point at the kept category (Google rows become 'duplicate' rows, like the 19 existing ones)
update public.category_map m
set final_id = v.keep,
    match_type = case when m.source = 'google' and m.source_id = v.dup then 'duplicate' else m.match_type end,
    reason = case when m.source = 'google' and m.source_id = v.dup
                  then 'same name already listed as ' || v.keep || ' (merged by category_7)' else m.reason end
from (values ('G1961', 'G1960'), ('G1041', 'G1005'), ('G0160', 'G0107'), ('G2153', 'G1979')) as v(dup, keep)
where m.final_id = v.dup;

update public.category_map m
set matched_google_id = v.keep
from (values ('G1961', 'G1960'), ('G1041', 'G1005'), ('G0160', 'G0107'), ('G2153', 'G1979')) as v(dup, keep)
where m.matched_google_id = v.dup;

-- 3) businesses on a copy go to the kept category
update public.businesses b
set final_category_id = v.keep
from (values ('G1961', 'G1960'), ('G1041', 'G1005'), ('G0160', 'G0107'), ('G2153', 'G1979')) as v(dup, keep)
where b.final_category_id = v.dup;

-- 4) from now on: a business written with a copy's id (e.g. by the next Overture load) gets the kept id
create or replace function public.businesses_category_keeper()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    if new.final_category_id is not null then
        new.final_category_id := coalesce((select c.duplicate_of from public.final_categories c
                                           where c.final_id = new.final_category_id),
                                          new.final_category_id);
    end if;
    return new;
end;
$$;

revoke all on function public.businesses_category_keeper() from public, anon, authenticated;

create or replace trigger businesses_category_keeper
before insert or update of final_category_id on public.businesses
for each row execute function public.businesses_category_keeper();

notify pgrst, 'reload schema';
