-- category_list_2.sql : 14 Google categories that businesses have but your list did not -> new subcategories.
-- ADDITIVE ONLY (insert, skipped if already there). IDs G2166-G2179 (Google), keyword = the Google name.
with new(id, name, grp) as (values
  ('G2166', 'Hypnotherapy service',    'Outpatient Care Facility'),
  ('G2167', 'Mental health clinic',    'Outpatient Care Facility'),
  ('G2168', 'Wellness center',         'Wellness Service'),
  ('G2169', 'Government hospital',     'Hospital'),
  ('G2170', 'Child psychologist',      'Outpatient Care Facility'),
  ('G2171', 'Social worker',           'Social or Community Service'),
  ('G2172', 'Occupational therapist',  'Outpatient Care Facility'),
  ('G2173', 'Meditation instructor',   'Wellness Service'),
  ('G2174', 'Sports medicine clinic',  'Outpatient Care Facility'),
  ('G2175', 'Physiotherapist',         'Outpatient Care Facility'),
  ('G2176', 'Speech pathologist',      'Outpatient Care Facility'),
  ('G2177', 'Training center',         'Place of Learning'),
  ('G2178', 'Psychosocial therapist',  'Outpatient Care Facility'),
  ('G2179', 'Childbirth class',        'Place of Learning')
), ins as (
  insert into public.category_items (id, group_id, name, source, note, sort)
  select n.id, g.id, n.name, 'google', 'added 2026-12-24: Google category found on businesses, not in your list',
         (select max(sort) from public.category_items) + row_number() over (order by n.id)
  from new n join public.category_groups g on g.name = n.grp
  on conflict (id) do nothing
  returning id, name
)
insert into public.category_keywords (item_id, keyword, source, sort)
select ins.id, ins.name, 'google', (select max(sort) from public.category_keywords) + row_number() over (order by ins.id)
from ins
on conflict (item_id, lower(keyword)) do nothing;

-- the new column for the switch: each business's subcategory in YOUR list (final_category_id stays as it is)
alter table public.businesses add column if not exists category_item_id text references public.category_items(id);
create index if not exists businesses_category_item on public.businesses (category_item_id) where merged_into_id is null;
