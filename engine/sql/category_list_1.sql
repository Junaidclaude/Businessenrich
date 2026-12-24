-- category_list_1.sql : YOUR category list (Google-based list + Overture merge) in the database.
-- ADDITIVE ONLY: 4 new tables + 1 view + policies. The old system (final_categories, category_map, businesses.
-- final_category_id, keywords) is NOT touched. Moving businesses / keywords to these IDs is a later, separate step.
--
--   category_groups    Business Category      C01 ...            (77 from Google + new ones from Overture)
--   category_items     Business Subcategory   G0001 (Google) / O0001 (new from Overture)
--   category_keywords  Keywords of a subcategory (one per row: the Google keyword, plus "similar" Overture names)
--   category_overture  every official Overture category: its row number, result (same / similar / new) and
--                      the subcategory it belongs to (this is what tells an Overture business its category)
-- Filled by engine/category_list_load.py from data/categories/category_list_final.xlsx (dry run first).

create table if not exists public.category_groups (
  id          text primary key check (id ~ '^C[0-9]{2,3}$'),
  name        text not null unique,
  source      text not null check (source in ('google', 'overture')),
  sort        integer not null,
  created_at  timestamptz not null default now()
);

create table if not exists public.category_items (
  id            text primary key check (id ~ '^[GO][0-9]{4}$'),
  group_id      text not null references public.category_groups(id),
  name          text not null,
  source        text not null check (source in ('google', 'overture')),
  overture_same text not null default '',          -- Overture row No. with the same name (Google rows)
  note          text not null default '',          -- why it is here (new from Overture)
  sort          integer not null,
  created_at    timestamptz not null default now()
);
create index if not exists category_items_group on public.category_items (group_id, sort);

create table if not exists public.category_keywords (
  id            bigint generated always as identity primary key,
  item_id       text not null references public.category_items(id),
  keyword       text not null check (length(btrim(keyword)) > 0),
  source        text not null check (source in ('google', 'similar', 'overture')),
  overture_row  text not null default '',          -- for "similar": the Overture row No.
  sort          integer not null,
  created_at    timestamptz not null default now()
);
create unique index if not exists category_keywords_unique on public.category_keywords (item_id, lower(keyword));
create index if not exists category_keywords_text on public.category_keywords (lower(keyword));

create table if not exists public.category_overture (
  overture_id   text primary key,                  -- official id, e.g. amusement_park (= businesses.overture_category)
  overture_row  text not null unique check (overture_row ~ '^O[0-9]{4}$'),
  name          text not null,
  group_name    text not null,                     -- Overture's own group (sheet 3 "Business Category")
  path          text not null default '',
  level         smallint,
  result        text not null check (result in ('same', 'similar', 'new')),
  item_id       text not null references public.category_items(id),
  created_at    timestamptz not null default now()
);
create index if not exists category_overture_item on public.category_overture (item_id);

-- read: any logged-in user; write: admins only (the loader uses the database owner, not the app)
alter table public.category_groups   enable row level security;
alter table public.category_items    enable row level security;
alter table public.category_keywords enable row level security;
alter table public.category_overture enable row level security;
drop policy if exists category_groups_read on public.category_groups;
create policy category_groups_read on public.category_groups for select to authenticated using (true);
drop policy if exists category_items_read on public.category_items;
create policy category_items_read on public.category_items for select to authenticated using (true);
drop policy if exists category_keywords_read on public.category_keywords;
create policy category_keywords_read on public.category_keywords for select to authenticated using (true);
drop policy if exists category_overture_read on public.category_overture;
create policy category_overture_read on public.category_overture for select to authenticated using (true);
drop policy if exists category_groups_admin on public.category_groups;
create policy category_groups_admin on public.category_groups for all to authenticated using (public.is_admin()) with check (public.is_admin());
drop policy if exists category_items_admin on public.category_items;
create policy category_items_admin on public.category_items for all to authenticated using (public.is_admin()) with check (public.is_admin());
drop policy if exists category_keywords_admin on public.category_keywords;
create policy category_keywords_admin on public.category_keywords for all to authenticated using (public.is_admin()) with check (public.is_admin());
drop policy if exists category_overture_admin on public.category_overture;
create policy category_overture_admin on public.category_overture for all to authenticated using (public.is_admin()) with check (public.is_admin());
grant select, insert, update, delete on public.category_groups, public.category_items, public.category_keywords,
  public.category_overture to authenticated;
revoke all on public.category_groups, public.category_items, public.category_keywords, public.category_overture from anon;

-- one row per business category with its counts (for the admin page's left list)
create or replace view public.category_group_summary with (security_invoker = true) as
  select g.id, g.name, g.source, g.sort,
         count(i.id)                                                  as items,
         count(i.id) filter (where i.source = 'google')               as google_items,
         count(i.id) filter (where i.source = 'overture')             as new_items,
         count(i.id) filter (where i.overture_same <> '')             as same_items,
         (select count(*) from public.category_keywords k join public.category_items i2 on i2.id = k.item_id
           where i2.group_id = g.id and k.source = 'similar')         as similar_keywords
  from public.category_groups g
  left join public.category_items i on i.group_id = g.id
  group by g.id;
grant select on public.category_group_summary to authenticated;
revoke all on public.category_group_summary from anon;

notify pgrst, 'reload schema';
