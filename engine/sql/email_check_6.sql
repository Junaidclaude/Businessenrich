-- email_check_6.sql: rename email_best.valid_emails -> likely_good_count (the rules v1 name no longer fits)
--
-- The column counts a business's likely_good emails. Nothing is removed and no value changes: only the name.
-- Who reads it (checked on 24 Dec 2026):
--   * engine/email_validate.py: reads and writes it, and picks the name by itself (best_count_col): it works
--     before AND after this file runs, so the order does not matter.
--   * no view, no function, no website page and nothing in the deployed code (git HEAD) uses it.
-- Undo (if ever needed): alter table public.email_best rename column likely_good_count to valid_emails;
--
-- Run by: python engine/run_sql.py engine/sql/email_check_6.sql --apply   (after the user's OK)

begin;

alter table public.email_best rename column valid_emails to likely_good_count;
comment on column public.email_best.likely_good_count is
    'how many of the business''s emails are likely_good (called valid_emails before rules v3)';

commit;
