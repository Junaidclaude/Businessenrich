-- email_check_13.sql: Find email keeps what the public profile check said, also when nothing was found.
--
-- email_finder_searches.profiles (new, nullable): what Gravatar and keys.openpgp.org answered about the search's
-- guessed addresses, shown on Admin > Email check > Find email:
--   {"gravatar": {"asked": 13, "found": ["a@x.com"], "failed": 0}, "pgp": {"asked": 13, "found": [], "failed": 2}}
--   found = the addresses with a profile, failed = how many did not answer (timeout, rate limit)
-- null = the search ran before this column existed. Only a column is added: no row is changed or removed, and the
-- table's policies (admins read and add) stay as they are.

alter table public.email_finder_searches add column if not exists profiles jsonb;
comment on column public.email_finder_searches.profiles is
    'Find email: what Gravatar / keys.openpgp.org said about the guesses {"gravatar"|"pgp": {asked, found[], failed}}; null = not saved';
