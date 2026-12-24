-- email_check_4.sql: remember how long a domain has given no DNS answer (email check rules v2: unreachable_domain)
--
-- A domain with no DNS answer (timeout / server failure) on 5 runs in a row over at least 14 days becomes
-- "unreachable_domain" (status risky, never invalid) and is then asked only every 30 days instead of on every run.
-- Additions only: 2 new columns on email_domains, nothing dropped or changed.
--
-- Run by: python engine/run_sql.py engine/sql/email_check_4.sql --apply   (after the user's OK)

begin;

alter table public.email_domains add column if not exists dns_fail_runs smallint not null default 0;
alter table public.email_domains add column if not exists dns_fail_since timestamptz;

comment on column public.email_domains.dns_fail_runs is
    'runs in a row without a DNS answer (timeout / server failure); 0 once the domain answers. 5+ over 14+ days = unreachable_domain';
comment on column public.email_domains.dns_fail_since is
    'when the current run of no DNS answers started (null when the domain answers)';

commit;
