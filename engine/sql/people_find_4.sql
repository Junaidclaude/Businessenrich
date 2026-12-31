-- people_find_4.sql: Find email > Teach the format: the address format a company uses, taught by hand.
-- ADDITIVE: one new table. No row of another table is changed or removed.
--
--   domain       the company's website domain (as the Find email tab reads it from the website, e.g. shop.com.au)
--   pattern      the format, written with first, last, f, l, f2, l2 ... and . _ - (e.g. first.last, f2l2)
--   mail_domain  the domain of the addresses when it is not the website's ('' = the same)
-- Only the format is kept, never the example address it was read from.
-- With a format taught, Find email asks only that address of each person of the company (lib/peopleEmail.ts), and
-- engine/people_find.py stops counting the company's earlier refused people (stop_refusing_domains).
-- Until this file is run the Find email tab works as before; only the "Teach the format" box says the table is missing.

create table if not exists public.email_formats (
    domain      text primary key check (domain = lower(domain) and domain <> ''),
    pattern     text not null check (pattern ~ '^[a-z0-9._-]{1,20}$'),
    mail_domain text not null default '' check (mail_domain = lower(mail_domain)),
    created_by  uuid default auth.uid(),
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);
comment on table public.email_formats is
    'Admin > People finder > Find email: the address format of a company, taught by hand (no example address is kept)';

alter table public.email_formats enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_formats' and policyname = 'email_formats_read') then
        create policy email_formats_read on public.email_formats for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_formats' and policyname = 'email_formats_add') then
        create policy email_formats_add on public.email_formats for insert to authenticated with check (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_formats' and policyname = 'email_formats_change') then
        create policy email_formats_change on public.email_formats for update to authenticated
            using (public.is_admin()) with check (public.is_admin());
    end if;
end $$;
revoke all on public.email_formats from anon;
grant select, insert, update on public.email_formats to authenticated;   -- admins only (policies)
