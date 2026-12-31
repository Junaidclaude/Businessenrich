-- people_find_5.sql: Find email > Teach the format: a person's find can now have the rule 'taught' (only the
-- address in the company's taught format was asked; lib/peopleEmail.ts).
-- Changes only the check on people_email_finds.rule: the old check is replaced by the same list plus 'taught'.
-- No row is changed or removed (every existing row has one of the old values, so the new check holds for it).

alter table public.people_email_finds drop constraint if exists people_email_finds_rule_check;
alter table public.people_email_finds add constraint people_email_finds_rule_check
    check (rule in ('all', 'top', 'taught', 'profile', 'accept_all_known', 'skip'));
