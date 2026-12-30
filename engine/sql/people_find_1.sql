-- people_find_1.sql: Admin > People finder (find a company's people from a chosen source, then their emails).
-- ADDITIVE: new columns, two new tables, two functions, one check made wider. No row is changed or removed.
--
-- 1. businesses.register_ids   the company's id in a government register once it was matched there, so the next
--                              search does not have to match it again: {"nz": "9429…", "au_abn": "51…", "uk": "0123…"}
-- 2. people                    source may now also be linkedin / register_nz / register_au_abn / register_uk (the
--                              check is replaced by a wider one: every value allowed before is still allowed);
--                              source_job_id = the people_find_jobs row that found the person;
--                              email_score (0..100) / email_status / email_checked_at = the best email the
--                              Find email tab found for the person (people.email keeps the address, email_label
--                              'inferred' = guessed and checked, 'published' = shown on a page)
-- 3. people_find_jobs          one search: source (website / linkedin / register_nz / register_au_abn /
--                              register_uk), the companies (people_find_items), progress. Website and register jobs
--                              are run by the server (engine/people_find.py --serve, cron); linkedin jobs by
--                              engine/people_find.py --linkedin on the PC (your own LinkedIn login).
-- 4. people_find_start(source, country, company ids, label)   admins only: makes a job and its items
--    people_find_stop(job)                                    admins only: asks the runner to stop
-- Admins read both tables; only these functions and the engine (database owner) write them.

alter table public.businesses add column if not exists register_ids jsonb not null default '{}';

alter table public.people add column if not exists source_job_id    bigint;
alter table public.people add column if not exists email_score      smallint;
alter table public.people add column if not exists email_status     text not null default '';
alter table public.people add column if not exists email_checked_at timestamptz;

alter table public.people drop constraint if exists people_source_check;
alter table public.people add constraint people_source_check check (source = any (array[
    'website_crawl', 'overture', 'google', 'staff', 'linkedin', 'register_nz', 'register_au_abn', 'register_uk']));

create table if not exists public.people_find_jobs (
    id              bigserial primary key,
    source          text not null check (source in ('website', 'linkedin', 'register_nz', 'register_au_abn', 'register_uk')),
    country         text not null default '',
    label           text not null default '',
    status          text not null default 'queued' check (status in ('queued', 'running', 'done', 'stopped', 'failed')),
    total           int  not null default 0,
    done            int  not null default 0,
    failed          int  not null default 0,
    people_found    int  not null default 0,
    people_added    int  not null default 0,
    progress_text   text not null default '',
    error           text not null default '',
    stop_requested  boolean not null default false,
    claimed_by      text not null default '',
    heartbeat_at    timestamptz,
    created_by      uuid default auth.uid(),
    created_at      timestamptz not null default now(),
    started_at      timestamptz,
    finished_at     timestamptz
);
create index if not exists people_find_jobs_status_idx on public.people_find_jobs (status, id);
comment on table public.people_find_jobs is
    'Admin > People finder: one people search (source + companies in people_find_items) and its progress';

create table if not exists public.people_find_items (
    id           bigserial primary key,
    job_id       bigint not null references public.people_find_jobs (id) on delete cascade,
    business_id  bigint not null references public.businesses (id) on delete cascade,
    pos          int  not null,
    status       text not null default 'pending' check (status in ('pending', 'done', 'failed', 'skipped')),
    found        int  not null default 0,          -- people the source showed
    added        int  not null default 0,          -- of them, new in people
    detail       text not null default '',         -- one line: what happened (no page / not in the register / …)
    done_at      timestamptz,
    unique (job_id, business_id)
);
create index if not exists people_find_items_job_idx on public.people_find_items (job_id, status, pos);
comment on table public.people_find_items is 'Admin > People finder: the companies of a people search and what each gave';

alter table public.people_find_jobs  enable row level security;
alter table public.people_find_items enable row level security;
do $$
begin
    if not exists (select 1 from pg_policies where tablename = 'people_find_jobs' and policyname = 'people_find_jobs_read') then
        create policy people_find_jobs_read on public.people_find_jobs for select to authenticated using (public.is_admin());
    end if;
    if not exists (select 1 from pg_policies where tablename = 'people_find_items' and policyname = 'people_find_items_read') then
        create policy people_find_items_read on public.people_find_items for select to authenticated using (public.is_admin());
    end if;
end $$;
revoke all on public.people_find_jobs, public.people_find_items from anon;

create or replace function public.people_find_start(p_source text, p_country text, p_ids bigint[], p_label text)
returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    jid bigint;
    n   int := coalesce(array_length(p_ids, 1), 0);
begin
    if not public.is_admin() then raise exception 'admins only'; end if;
    if p_source not in ('website', 'linkedin', 'register_nz', 'register_au_abn', 'register_uk') then
        raise exception 'unknown source %', p_source;
    end if;
    if n = 0 then raise exception 'no companies chosen'; end if;
    if n > 5000 then raise exception 'at most 5000 companies in one search'; end if;
    insert into people_find_jobs (source, country, label)
    values (p_source, upper(left(coalesce(p_country, ''), 2)), left(coalesce(p_label, ''), 120))
    returning id into jid;
    insert into people_find_items (job_id, business_id, pos)
    select jid, u.id, min(u.ord)::int
      from unnest(p_ids) with ordinality as u(id, ord)
      join businesses b on b.id = u.id
     group by u.id;
    update people_find_jobs set total = (select count(*) from people_find_items where job_id = jid) where id = jid;
    return jid;
end $$;

create or replace function public.people_find_stop(p_job bigint)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    if not public.is_admin() then raise exception 'admins only'; end if;
    update people_find_jobs
       set stop_requested = true,
           status = case when status = 'queued' then 'stopped' else status end,
           finished_at = case when status = 'queued' then now() else finished_at end
     where id = p_job;
end $$;

revoke all on function public.people_find_start(text, text, bigint[], text) from public, anon;
revoke all on function public.people_find_stop(bigint) from public, anon;
grant execute on function public.people_find_start(text, text, bigint[], text) to authenticated;
grant execute on function public.people_find_stop(bigint) to authenticated;
