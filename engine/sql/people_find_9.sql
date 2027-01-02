-- people_find_9.sql: People finder > Find email > Settings > Third check.
-- ADDITIVE: one new column on email_find_settings (people_find_8.sql). No row is changed or removed.
--
--   step3   when every address of the last check was refused (the company's format, then the ones next to it), ask
--           the other combinations too (engine/people_find.py next_step). Off until turned on in Settings.
-- Until this file is run the third check is off.

alter table public.email_find_settings add column if not exists step3 boolean not null default false;
comment on column public.email_find_settings.step3 is
    'Find email: when every asked address was refused, ask the other combinations in a third check';
