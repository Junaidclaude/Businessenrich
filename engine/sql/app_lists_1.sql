-- app_lists_1.sql : saved lists (like Apollo "Lists"). ADDITIVE ONLY: 3 new tables, indexes, policies, grants.
-- Nothing existing is changed or removed.
--
--   lists           one row per list: who owns it, its name, and whether it holds companies or people
--   list_companies  which companies are in a company list
--   list_people     which people are in a people list
--
-- Privacy: every list belongs to ONE login user (owner_id = auth.uid()). Row level security means a user can only
-- see, add to, rename or empty their OWN lists. Other users (and admins) can't see them through the app.
-- Removing an item / deleting a list in the app only touches these list tables, never a company or a person.

create table if not exists public.lists (
  id          bigint generated always as identity primary key,
  owner_id    uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name        text not null check (length(btrim(name)) between 1 and 80),
  kind        text not null check (kind in ('companies', 'people')),
  note        text not null default '' check (length(note) <= 500),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index if not exists lists_owner on public.lists (owner_id, kind);

create table if not exists public.list_companies (
  list_id      bigint not null references public.lists(id) on delete cascade,
  business_id  bigint not null references public.businesses(id) on delete cascade,
  added_at     timestamptz not null default now(),
  primary key (list_id, business_id)
);
create index if not exists list_companies_business on public.list_companies (business_id);

create table if not exists public.list_people (
  list_id    bigint not null references public.lists(id) on delete cascade,
  person_id  bigint not null references public.people(id) on delete cascade,
  added_at   timestamptz not null default now(),
  primary key (list_id, person_id)
);
create index if not exists list_people_person on public.list_people (person_id);

alter table public.lists          enable row level security;
alter table public.list_companies enable row level security;
alter table public.list_people    enable row level security;

-- lists: owner only
drop policy if exists lists_own on public.lists;
create policy lists_own on public.lists for all to authenticated
  using (owner_id = (select auth.uid())) with check (owner_id = (select auth.uid()));

-- items: only inside a list you own, and only the right kind of list
drop policy if exists list_companies_own on public.list_companies;
create policy list_companies_own on public.list_companies for all to authenticated
  using (exists (select 1 from public.lists l where l.id = list_id and l.owner_id = (select auth.uid())))
  with check (exists (select 1 from public.lists l where l.id = list_id and l.owner_id = (select auth.uid()) and l.kind = 'companies'));

drop policy if exists list_people_own on public.list_people;
create policy list_people_own on public.list_people for all to authenticated
  using (exists (select 1 from public.lists l where l.id = list_id and l.owner_id = (select auth.uid())))
  with check (exists (select 1 from public.lists l where l.id = list_id and l.owner_id = (select auth.uid()) and l.kind = 'people'));

grant select, insert, update, delete on public.lists, public.list_companies, public.list_people to authenticated;
revoke all on public.lists, public.list_companies, public.list_people from anon;

-- one call for the Lists page: my lists with how many items each has
create or replace view public.my_lists with (security_invoker = true) as
  select l.id, l.name, l.kind, l.note, l.created_at, l.updated_at,
         case when l.kind = 'companies' then (select count(*) from public.list_companies c where c.list_id = l.id)
              else (select count(*) from public.list_people p where p.list_id = l.id) end as items
  from public.lists l
  where l.owner_id = (select auth.uid());
grant select on public.my_lists to authenticated;
revoke all on public.my_lists from anon;
