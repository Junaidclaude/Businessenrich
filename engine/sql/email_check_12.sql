-- email_check_12.sql: a bounce can be cancelled (a test click, or the address turned out to work).
--
-- 1. email_events: new event 'bounce_cleared'. A hard_bounce no longer counts when a bounce_cleared of the same
--    address came after it (email_validate.read_events); a later hard_bounce counts again. The table stays add-only:
--    nothing is changed or removed, the cancel is a new row.
-- 2. email_finder_feedback: new outcome 'cleared' (Undo on Admin > Email check > Find email): the address has no mark
--    again, and its pattern is no longer pushed last on its domain.
-- 3. email_finder_mark (replaced, same arguments):
--      bounced   adds a hard_bounce unless the address's latest bounce event already is one
--      worked    the address exists: also adds a bounce_cleared when its latest bounce event is a hard_bounce
--      cleared   (Undo) the same bounce_cleared, and the mark is removed
-- The two checks are replaced with wider ones (every value allowed before is still allowed). No row is changed.
--
-- Run:
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_12.sql            dry run
--   .venv\Scripts\python.exe engine\run_sql.py engine\sql\email_check_12.sql --apply

begin;

-- 1. event bounce_cleared -----------------------------------------------------------------------------------------------
alter table public.email_events drop constraint email_events_event_check;
alter table public.email_events add constraint email_events_event_check
    check (event in ('sent', 'hard_bounce', 'soft_bounce', 'complaint', 'unsubscribed', 'do_not_contact', 'bounce_cleared'));
comment on table public.email_events is
    'add-only log of what happened to an address: hard_bounce -> invalid (until a later bounce_cleared); '
    'complaint / unsubscribed / do_not_contact -> suppressed (never used again)';

-- 2. outcome cleared ----------------------------------------------------------------------------------------------------
alter table public.email_finder_feedback drop constraint email_finder_feedback_outcome_check;
alter table public.email_finder_feedback add constraint email_finder_feedback_outcome_check
    check (outcome in ('worked', 'bounced', 'cleared'));

-- 3. mark / undo --------------------------------------------------------------------------------------------------------
create or replace function public.email_finder_mark(p_job bigint, p_email text, p_outcome text, p_pattern text default '')
returns void
language plpgsql security definer set search_path = '' as $$
declare
    e text := lower(btrim(coalesce(p_email, '')));
    last_bounce text;
begin
    if not public.is_admin() then
        raise exception 'only admins can mark found emails';
    end if;
    if p_outcome not in ('worked', 'bounced', 'cleared') then
        raise exception 'outcome must be worked, bounced or cleared';
    end if;
    if not exists (select 1 from public.email_verify_items where job_id = p_job and email = e) then
        raise exception 'that address is not in this search';
    end if;
    insert into public.email_finder_feedback (job_id, domain, email, pattern, outcome)
    values (p_job, split_part(e, '@', 2), e, left(coalesce(p_pattern, ''), 20), p_outcome);

    select event into last_bounce from public.email_events
     where email = e and event in ('hard_bounce', 'bounce_cleared')
     order by event_at desc, id desc limit 1;
    if p_outcome = 'bounced' and last_bounce is distinct from 'hard_bounce' then
        insert into public.email_events (email, event, event_at, note)
        values (e, 'hard_bounce', now(), 'Find email: marked bounced by hand (search ' || p_job || ')');
    elsif p_outcome in ('worked', 'cleared') and last_bounce = 'hard_bounce' then
        insert into public.email_events (email, event, event_at, note)
        values (e, 'bounce_cleared', now(),
                'Find email: ' || case p_outcome when 'worked' then 'marked as worked' else 'bounce mark undone' end
                || ' by hand (search ' || p_job || ')');
    end if;
end $$;
revoke all on function public.email_finder_mark(bigint, text, text, text) from public;
revoke all on function public.email_finder_mark(bigint, text, text, text) from anon;
grant execute on function public.email_finder_mark(bigint, text, text, text) to authenticated;

commit;
