-- people_find_8.sql: People finder > Find email > Settings: what a search does, set by the admin before a run.
-- ADDITIVE: one new table with one row. No row of another table is changed or removed.
--
--   combos          the address formats asked ('{}' = the usual 13)
--   only_needed     ask the mail server only what is needed (lib/peopleEmail.ts)
--   step2           when the company's format is refused, ask the addresses next to it in a second check
--   step2_max       at most this many addresses in that second check
--   middle_names    in the second check, also the format made with the middle parts of a long name
--   learn_format    when a person's address is found (the mail server said yes, or it worked) at a company without a
--                   format, save that format for the company (engine/people_find.py)
--   learn_verified  mark such a learned format verified
-- Until this file is run Find email works with these values as written below (the defaults).

create table if not exists public.email_find_settings (
    id             integer primary key default 1 check (id = 1),
    combos         text[] not null default '{}',
    only_needed    boolean not null default true,
    step2          boolean not null default true,
    step2_max      integer not null default 9 check (step2_max between 1 and 20),
    middle_names   boolean not null default true,
    learn_format   boolean not null default false,
    learn_verified boolean not null default false,
    updated_at     timestamptz not null default now()
);
comment on table public.email_find_settings is 'People finder > Find email > Settings: one row, set by the admin before a run';

insert into public.email_find_settings (id) values (1) on conflict (id) do nothing;

alter table public.email_find_settings enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_find_settings' and policyname = 'email_find_settings_read') then
        create policy email_find_settings_read on public.email_find_settings for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_find_settings' and policyname = 'email_find_settings_change') then
        create policy email_find_settings_change on public.email_find_settings for update to authenticated
            using (public.is_admin()) with check (public.is_admin());
    end if;
end $$;
revoke all on public.email_find_settings from anon;
grant select, update on public.email_find_settings to authenticated;   -- admins only (policies)
