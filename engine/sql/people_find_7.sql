-- people_find_7.sql: pacing of the mailbox check, per mail provider, with an automatic safety pause.
-- ADDITIVE: one new table with 3 starting rows. No row of another table is changed or removed.
--
-- Some mail providers (Microsoft 365 most of all) stop answering a company's addresses after about 20 questions in a
-- short time. The email checker (engine/email_validate.py) now reads this table before it takes the next Find email
-- job (a job whose addresses are all of ONE company domain). Lists of many domains are never held.
--
--   provider              as email_domains.mx_provider writes it (Microsoft, Google, Zoho ...); 'other' = every
--                         provider without a row of its own
--   per_batch             at most this many addresses of one company domain are asked in wait_minutes
--                         (null = no limit: normal speed)
--   wait_minutes          the length of that window
--   silent_after          safety: when the last N answers of a company domain were all "no answer" (unknown,
--                         not_probed, blocked, no_connect), that domain waits silent_pause_minutes (0 = off)
--   silent_pause_minutes  the length of that safety pause
-- A held job stays queued (its step says why and until when); nothing fails and nothing is asked in vain.
-- Until this file is run the email checker works as before.

create table if not exists public.email_pacing (
    provider             text primary key check (provider <> ''),
    per_batch            integer check (per_batch is null or per_batch between 1 and 1000),
    wait_minutes         integer not null default 15 check (wait_minutes between 1 and 1440),
    silent_after         integer not null default 3 check (silent_after between 0 and 100),
    silent_pause_minutes integer not null default 30 check (silent_pause_minutes between 1 and 1440),
    updated_at           timestamptz not null default now()
);
comment on table public.email_pacing is
    'Email checker: how many addresses of one company domain are asked per time window, per mail provider, and the safety pause';

insert into public.email_pacing (provider, per_batch, wait_minutes, silent_after, silent_pause_minutes) values
    ('Microsoft', 5, 15, 3, 30),
    ('Google', 20, 5, 3, 30),
    ('other', null, 15, 3, 30)
on conflict (provider) do nothing;

alter table public.email_pacing enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_pacing' and policyname = 'email_pacing_read') then
        create policy email_pacing_read on public.email_pacing for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_pacing' and policyname = 'email_pacing_add') then
        create policy email_pacing_add on public.email_pacing for insert to authenticated with check (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_pacing' and policyname = 'email_pacing_change') then
        create policy email_pacing_change on public.email_pacing for update to authenticated
            using (public.is_admin()) with check (public.is_admin());
    end if;
end $$;
revoke all on public.email_pacing from anon;
grant select, insert, update on public.email_pacing to authenticated;   -- admins only (policies)
