-- people_find_6.sql: Find email > Company email formats: a format can be marked verified, and turned off.
-- ADDITIVE: two new columns on email_formats. No row is changed or removed.
--
--   verified  you know an address in this format works (it came from the company, a reply, a verified check)
--   active    false = the format is turned off: Find email works for the company as if none was taught
-- (A wrong format is turned off, not deleted.)

alter table public.email_formats add column if not exists verified boolean not null default false;
alter table public.email_formats add column if not exists active   boolean not null default true;

comment on column public.email_formats.verified is 'Find email: an address in this format is known to work (marked by hand)';
comment on column public.email_formats.active is 'Find email: false = turned off, the company is searched as if no format was taught';
