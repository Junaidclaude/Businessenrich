-- email_check_11.sql: Find email learns (Admin > Email check > Find email).
--
-- 1. New table email_finder_searches: one row per Find job. The person's first / last name, the domain, and what was
--    known about the domain's address pattern when the search started (guess = the pattern, known = the addresses that
--    show it, from our database, earlier finds, your feedback and the company's own website).
-- 2. New table email_finder_feedback (add-only): you mark a guessed address "worked" (mail delivered) or "bounced".
--    The next search on that domain puts the pattern that worked first and the one that bounced last.
-- 3. New function email_finder_mark(job, email, outcome, pattern): admins only. Saves the feedback; "bounced" also
--    adds a hard_bounce to email_events (the existing add-only table), so the checker marks that address invalid
--    everywhere, as with any other bounce.
-- Nothing is changed or deleted in the existing data. Only admins can read the new rows.
--
-- Run:
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_11.sql            dry run
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_11.sql --apply

begin;

-- 1. searches ---------------------------------------------------------------------------------------------------------
create table if not exists public.email_finder_searches (
    job_id      bigint primary key references public.email_verify_jobs (id) on delete cascade,
    domain      text not null,
    first_name  text not null default '',
    last_name   text not null default '',
    guess       text not null default '',          -- the domain's pattern when the search started ('' = not known)
    guess_why   text not null default '',          -- one line: where that pattern comes from
    known       jsonb not null default '[]',       -- [{"e": address, "src": db|find|feedback|site, "p": pattern}]
    created_by  uuid default auth.uid(),
    created_at  timestamptz not null default now()
);
create index if not exists email_finder_searches_domain_idx on public.email_finder_searches (domain);
comment on table public.email_finder_searches is
    'Find email: the name, domain and the domain''s known address pattern of each find job (email_verify_jobs)';

alter table public.email_finder_searches enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_finder_searches' and policyname = 'email_finder_searches_read') then
        create policy email_finder_searches_read on public.email_finder_searches for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'email_finder_searches' and policyname = 'email_finder_searches_add') then
        create policy email_finder_searches_add on public.email_finder_searches for insert to authenticated with check (public.is_admin());
    end if;
end $$;
revoke all on public.email_finder_searches from anon;
revoke all on public.email_finder_searches from authenticated;
grant select, insert on public.email_finder_searches to authenticated;     -- admins only (the policies above)

-- 2. feedback (add-only) ----------------------------------------------------------------------------------------------
create table if not exists public.email_finder_feedback (
    id          bigint generated always as identity primary key,
    job_id      bigint references public.email_verify_jobs (id) on delete set null,
    domain      text not null,
    email       text not null check (email = lower(btrim(email)) and position('@' in email) > 1),
    pattern     text not null default '',          -- first.last, first, flast ... ('' = not one of the patterns)
    outcome     text not null check (outcome in ('worked', 'bounced')),
    created_by  uuid default auth.uid(),
    created_at  timestamptz not null default now()
);
create index if not exists email_finder_feedback_domain_idx on public.email_finder_feedback (domain);
create index if not exists email_finder_feedback_job_idx on public.email_finder_feedback (job_id);
comment on table public.email_finder_feedback is
    'Find email: an address marked by hand as worked (delivered) or bounced. Add-only: the latest mark counts.';

create or replace function public.email_finder_feedback_add_only() returns trigger
language plpgsql set search_path = '' as $$
begin
    if tg_op = 'UPDATE' then
        if old.job_id is not null and new.job_id is null
           and (new.id, new.domain, new.email, new.pattern, new.outcome, new.created_by, new.created_at)
               is not distinct from (old.id, old.domain, old.email, old.pattern, old.outcome, old.created_by, old.created_at) then
            return new;      -- the job was removed (on delete set null): the feedback itself stays
        end if;
    end if;
    raise exception 'email_finder_feedback is add-only: % is not allowed (mark the address again instead)', tg_op;
end $$;
create or replace trigger email_finder_feedback_add_only before update or delete on public.email_finder_feedback
    for each row execute function public.email_finder_feedback_add_only();
create or replace trigger email_finder_feedback_no_empty before truncate on public.email_finder_feedback
    for each statement execute function public.email_finder_feedback_add_only();

alter table public.email_finder_feedback enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'email_finder_feedback' and policyname = 'email_finder_feedback_read') then
        create policy email_finder_feedback_read on public.email_finder_feedback for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.email_finder_feedback from anon;
revoke all on public.email_finder_feedback from authenticated;
grant select on public.email_finder_feedback to authenticated;             -- rows are added only by email_finder_mark

-- 3. mark an address ----------------------------------------------------------------------------------------------------
create or replace function public.email_finder_mark(p_job bigint, p_email text, p_outcome text, p_pattern text default '')
returns void
language plpgsql security definer set search_path = '' as $$
declare
    e text := lower(btrim(coalesce(p_email, '')));
begin
    if not public.is_admin() then
        raise exception 'only admins can mark found emails';
    end if;
    if p_outcome not in ('worked', 'bounced') then
        raise exception 'outcome must be worked or bounced';
    end if;
    if not exists (select 1 from public.email_verify_items where job_id = p_job and email = e) then
        raise exception 'that address is not in this search';
    end if;
    insert into public.email_finder_feedback (job_id, domain, email, pattern, outcome)
    values (p_job, split_part(e, '@', 2), e, left(coalesce(p_pattern, ''), 20), p_outcome);
    if p_outcome = 'bounced'
       and not exists (select 1 from public.email_events where email = e and event = 'hard_bounce') then
        insert into public.email_events (email, event, event_at, note)
        values (e, 'hard_bounce', now(), 'Find email: marked bounced by hand (search ' || p_job || ')');
    end if;
end $$;
revoke all on function public.email_finder_mark(bigint, text, text, text) from public;
revoke all on function public.email_finder_mark(bigint, text, text, text) from anon;
grant execute on function public.email_finder_mark(bigint, text, text, text) to authenticated;

commit;
