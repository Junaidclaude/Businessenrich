-- people_p2_1.sql : P2 person details. ADDITIVE ONLY: new columns + indexes on public.people. Nothing removed.
--   prefix             Dr / Prof / A/Prof / Mr / Ms ... as written on the website
--   first_name/last_name  split from the name (middle names stay only in "name")
--   title              job title as written next to the name (else the crawler's role)
--   seniority          founder, owner, c_suite, partner, director, head, manager, senior, entry, staff, unknown
--   is_person          false = the crawler picked up a heading / group, not a person (row is kept, only marked)
--   not_person_reason  why it was marked
--   name_parsed_at     when people_names.py last filled these (null = not yet)
alter table public.people add column if not exists prefix            text not null default '';
alter table public.people add column if not exists first_name        text not null default '';
alter table public.people add column if not exists last_name         text not null default '';
alter table public.people add column if not exists title             text not null default '';
alter table public.people add column if not exists seniority         text not null default 'unknown';
alter table public.people add column if not exists is_person         boolean not null default true;
alter table public.people add column if not exists not_person_reason text not null default '';
alter table public.people add column if not exists name_parsed_at    timestamptz;

do $$ begin
  alter table public.people add constraint people_seniority_check check (seniority in
    ('founder','owner','c_suite','partner','director','head','manager','senior','entry','staff','unknown'));
exception when duplicate_object then null; end $$;

create index if not exists people_is_person_business on public.people (business_id) where is_person;
create index if not exists people_seniority on public.people (seniority) where is_person;
