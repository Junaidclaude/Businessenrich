-- email_check_8.sql: take the mailbox check API (QuickEmailVerification) out of the database again.
-- The code was removed: we build our own mailbox check (engine/email_smtp.py).
--
-- What it does:
--   1. drops the two API tables email_api_checks and email_api_usage. Both were EMPTY when this was written
--      (0 rows each, checked 2026-12-25); the guard below stops everything if a row has appeared since.
--   2. email_checks.level goes back to offline | dns | smtp (no row has level 'api': the guard checks that too).
-- What it keeps: the reason / do_not_contact columns and the do_not_contact event (email_check_7.sql) stay.
--
-- Run (the owner decides; it drops 2 empty tables):
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_8.sql            dry run
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_8.sql --apply --allow-destructive

do $$
begin
    if to_regclass('public.email_api_checks') is not null and exists (select 1 from public.email_api_checks) then
        raise exception 'email_api_checks has rows: nothing dropped';
    end if;
    if to_regclass('public.email_api_usage') is not null and exists (select 1 from public.email_api_usage) then
        raise exception 'email_api_usage has rows: nothing dropped';
    end if;
    if exists (select 1 from public.email_checks where level = 'api') then
        raise exception 'email_checks has rows with level api: nothing changed';
    end if;
end $$;

drop table if exists public.email_api_checks;
drop table if exists public.email_api_usage;

alter table public.email_checks drop constraint if exists email_checks_level_check;
alter table public.email_checks add constraint email_checks_level_check
    check (level in ('offline', 'dns', 'smtp'));
