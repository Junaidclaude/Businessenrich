-- email_check_10.sql: an honest mailbox check from a home IP (engine/email_smtp.py, email_validate.py).
--
-- 1. email_checker_heartbeat gets 4 columns (per checker machine, because the IP belongs to the machine):
--      ip_status      ok | blocked | unknown | no_connect | off   (IP self test: RCPT TO our own address at our own
--                     domain's mail server; blocked = our IP is on a blocklist such as the Spamhaus PBL)
--      ip_note        the mail server's own words ("550 5.7.1 ... blocked using Spamhaus")
--      ip_checked_at  when the self test ran
--      smtp_mode      one line: what the mailbox check does on that machine ("asks only Google mail servers ...")
-- 2. New table email_smtp_hosts: the circuit breaker per checker + mail-server host (ok | paused | blocked, why, until
--    when, the server's last words). The admin page shows it: "our IP is blocked by ...". It never says anything about
--    a mailbox.
-- Nothing is changed or deleted in the existing data. Only admins can read the new rows; only the engine writes them
-- (direct database connection).
--
-- Run:
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_10.sql            dry run
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_10.sql --apply

alter table public.email_checker_heartbeat add column if not exists ip_status text not null default '';
alter table public.email_checker_heartbeat add column if not exists ip_note text not null default '';
alter table public.email_checker_heartbeat add column if not exists ip_checked_at timestamptz;
alter table public.email_checker_heartbeat add column if not exists smtp_mode text not null default '';

create table if not exists public.email_smtp_hosts (
    checker       text not null,                      -- email-checker@<machine> (email_checker_heartbeat.name)
    host          text not null,                      -- mail server host name (MX)
    provider      text not null default '',           -- Google, Hostinger, ... (engine/email_rules.py MX_PROVIDERS)
    state         text not null default 'ok' check (state in ('ok', 'paused', 'blocked')),
    reason        text not null default '',           -- ok | no_connect | temp_refused | ip_blocked
    fails         integer not null default 0,         -- connection failures in a row
    trips         integer not null default 0,         -- how often it was paused / blocked
    last_code     integer not null default 0,         -- the server's last answer code (0 = no answer)
    last_text     text not null default '',           -- ... and its words
    paused_until  timestamptz,                        -- not asked before this time
    last_ok_at    timestamptz,
    last_fail_at  timestamptz,
    updated_at    timestamptz not null default now(),
    primary key (checker, host)
);
comment on table public.email_smtp_hosts is
    'circuit breaker of the own mailbox check (engine/email_smtp.py): per checker machine and mail server; about OUR IP, never about a mailbox';

alter table public.email_smtp_hosts enable row level security;
do $$ begin
    if not exists (select 1 from pg_policies where tablename = 'email_smtp_hosts' and policyname = 'email_smtp_hosts_read') then
        create policy email_smtp_hosts_read on public.email_smtp_hosts for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_smtp_hosts from anon, authenticated;
grant select on public.email_smtp_hosts to authenticated;
