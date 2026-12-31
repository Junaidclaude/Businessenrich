-- people_find_3.sql: Admin > People finder > LinkedIn: how many people work at a company.
-- ADDITIVE: three new columns on businesses. No row is changed or removed.
--
--   linkedin_members  the people LinkedIn lists for the company ("1,234 associated members" on its People tab)
--   company_size      the size LinkedIn shows ("11-50 employees", "10K+ employees")
--   company_size_at   when the LinkedIn source read them
-- engine/people_find.py --linkedin (your PC) fills them while it reads a company's People tab. Until this file is run
-- the run still works: only these numbers are not kept (they are in each company's "what happened" line).

alter table public.businesses add column if not exists linkedin_members integer;
alter table public.businesses add column if not exists company_size     text not null default '';
alter table public.businesses add column if not exists company_size_at  timestamptz;

comment on column public.businesses.linkedin_members is 'People LinkedIn lists for the company (associated members), read by the People finder LinkedIn source';
comment on column public.businesses.company_size is 'Company size LinkedIn shows (e.g. 11-50 employees), read by the People finder LinkedIn source';
comment on column public.businesses.company_size_at is 'When the People finder LinkedIn source read linkedin_members / company_size';
