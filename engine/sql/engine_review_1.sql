-- engine_review_1.sql  (PLAN_V2 U3: Review queue decisions + Google settings)
--
-- Sirf additions:
--  1. business_merges.decision ('' | 'accept' | 'reject') + decision_note. Web sirf decision likhta hai (admin function);
--     ACCEPT ka asli merge worker karta hai (secret key sirf PC par). REJECT: status 'rejected', data nahi badalta.
--  2. engine_settings: google_radius_km, google_zoom, cover_km (worker inhe google_area.py ko deta hai).
--  3. engine_decide_merge(id, decision, note): admin-only (SECURITY DEFINER), sirf status 'review' rows par.

alter table public.business_merges add column if not exists decision text not null default '';
alter table public.business_merges add column if not exists decision_note text not null default '';
do $$ begin
    alter table public.business_merges add constraint business_merges_decision_check
        check (decision in ('', 'accept', 'reject'));
exception when duplicate_object then null; end $$;

alter table public.engine_settings add column if not exists google_radius_km numeric not null default 5;
alter table public.engine_settings add column if not exists google_zoom integer not null default 13;
alter table public.engine_settings add column if not exists cover_km numeric not null default 5;
do $$ begin
    alter table public.engine_settings add constraint engine_settings_google_check
        check (google_radius_km between 1 and 20 and google_zoom between 10 and 17 and cover_km between 0 and 20);
exception when duplicate_object then null; end $$;

create or replace function public.engine_decide_merge(p_id bigint, p_decision text, p_note text default '')
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    v public.business_merges%rowtype;
begin
    if not public.is_admin() then raise exception 'only admins can decide merges'; end if;
    if p_decision not in ('accept', 'reject', '') then raise exception 'decision must be accept, reject or empty'; end if;
    select * into v from public.business_merges where id = p_id for update;
    if not found then raise exception 'merge % not found', p_id; end if;
    if v.status not in ('review', 'rejected') then
        raise exception 'merge % is %, only review items can be decided', p_id, v.status;
    end if;
    if v.status = 'rejected' and p_decision <> '' then
        raise exception 'merge % is already rejected (use "undo decision" first)', p_id;
    end if;
    update public.business_merges
       set decision = p_decision,
           decision_note = left(coalesce(p_note, ''), 300),
           status = case when p_decision = 'reject' then 'rejected' else 'review' end,
           decided_by = case when p_decision = '' then null else auth.uid() end,
           decided_at = case when p_decision = '' then null else now() end
     where id = p_id;
    return case p_decision when 'accept' then 'accepted: the engine merges it on its next round'
                           when 'reject' then 'rejected: both rows stay separate'
                           else 'decision cleared: back in the queue' end;
end
$$;

revoke all on function public.engine_decide_merge(bigint, text, text) from public, anon;
grant execute on function public.engine_decide_merge(bigint, text, text) to authenticated;

notify pgrst, 'reload schema';
