-- people_find_2.sql: Admin > People finder > Find email (the best email of the people of your companies).
-- ADDITIVE: two new tables. No row is changed or removed.
--
-- 1. people_email_batches   one "Find emails" click: which people (people_email_finds), which combinations
-- 2. people_email_finds     one person of it:
--                             cands   every address guessed, best first: [{e, p (pattern), s (chance 0..100 that it
--                                     is theirs when the mail server cannot tell), via (gravatar / pgp: a public
--                                     profile uses it), a (1 = asked at the mail server)}]
--                             rule    how much the mail server was asked: all = every combination, top = only the 3
--                                     most likely (the domain's pattern is known), profile = only the address with a
--                                     public profile, accept_all_known = none (the domain says yes to every address,
--                                     seen in the last 30 days), skip = nothing (no website, no mail, no first name)
--                             job_id  the Email finder search (email_verify_jobs, label "Find: …") with the asked ones
--                             result  worked / verified / profile / accept_all / no_answer / not_found
-- The website plans the searches and starts them (admins insert both tables). engine/people_find.py --serve (server
-- cron) waits for each check, then saves the best address on the person: people.email (email_label 'inferred'),
-- email_score, email_status (= result), email_checked_at. A published email is never replaced.

create table if not exists public.people_email_batches (
    id          bigserial primary key,
    label       text not null default '',
    combos      text not null default '',          -- the combinations chosen on the form (comma separated)
    needed_only boolean not null default true,     -- true = ask the mail server only what is needed
    total       int  not null default 0,
    created_by  uuid default auth.uid(),
    created_at  timestamptz not null default now()
);
comment on table public.people_email_batches is 'Admin > People finder > Find email: one search for the emails of some people';

create table if not exists public.people_email_finds (
    id          bigserial primary key,
    batch_id    bigint not null references public.people_email_batches (id) on delete cascade,
    person_id   bigint not null references public.people (id) on delete cascade,
    pos         int  not null default 0,
    job_id      bigint references public.email_verify_jobs (id) on delete set null,
    domain      text not null default '',
    rule        text not null default 'all' check (rule in ('all', 'top', 'profile', 'accept_all_known', 'skip')),
    asked       int  not null default 0,
    total       int  not null default 0,
    cands       jsonb not null default '[]',
    status      text not null default 'checking' check (status in ('checking', 'done', 'skipped', 'failed')),
    result      text not null default '' check (result in ('', 'worked', 'verified', 'profile', 'accept_all',
                                                           'no_answer', 'not_found')),
    best_email  text not null default '',
    best_score  smallint not null default 0,
    detail      text not null default '',
    created_at  timestamptz not null default now(),
    done_at     timestamptz,
    unique (batch_id, person_id)
);
create index if not exists people_email_finds_batch_idx    on public.people_email_finds (batch_id, pos);
create index if not exists people_email_finds_checking_idx on public.people_email_finds (status) where status = 'checking';
create index if not exists people_email_finds_person_idx   on public.people_email_finds (person_id);
create index if not exists people_email_finds_job_idx      on public.people_email_finds (job_id);
comment on table public.people_email_finds is
    'Admin > People finder > Find email: one person of a search, the addresses guessed and the best one';

alter table public.people_email_batches enable row level security;
alter table public.people_email_finds   enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'people_email_batches' and policyname = 'people_email_batches_read') then
        create policy people_email_batches_read on public.people_email_batches for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'people_email_batches' and policyname = 'people_email_batches_add') then
        create policy people_email_batches_add on public.people_email_batches for insert to authenticated with check (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'people_email_finds' and policyname = 'people_email_finds_read') then
        create policy people_email_finds_read on public.people_email_finds for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'people_email_finds' and policyname = 'people_email_finds_add') then
        create policy people_email_finds_add on public.people_email_finds for insert to authenticated with check (public.is_admin());
    end if;
end $$;
revoke all on public.people_email_batches, public.people_email_finds from anon;
grant select, insert on public.people_email_batches, public.people_email_finds to authenticated;   -- admins only (policies)
grant usage on sequence public.people_email_batches_id_seq, public.people_email_finds_id_seq to authenticated;
