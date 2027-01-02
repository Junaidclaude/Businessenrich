-- people_find_10.sql: Company email formats may use the new format parts (web/lib/emailFinder.ts): the middle name
-- (middle, m, m2), letters X to Y (f[2-3]), the birth date ({yyyy} {yy} {mm} {dd}) and a fixed text ({au}).
-- Changes only the check on email_formats.pattern: the old check (a-z 0-9 . _ -, at most 20) is replaced by one that
-- also lets [ ] { } through, at most 40. No row is changed or removed; every saved format passes the new check.

alter table public.email_formats drop constraint if exists email_formats_pattern_check;
alter table public.email_formats add constraint email_formats_pattern_check
    check (pattern ~ '^[a-z0-9._{}\[\]-]{1,40}$');
