-- social_junk_cleanup_1.sql (2026-12-25): junk social links out, 3 handles fixed, 3 LinkedIn links to their person.
-- Junk = never the business's own profile (engine/social_filter.py): twitter.com/intent, instagram.com/accounts/login,
-- facebook.com/share/..., youtu.be/<video>, the website builder's / platform's own accounts (wix, howyoutubeworks,
-- go.milkshake). 52 rows by id (the id AND the old handle must still match). Facebook /people/ and /pg/ links: the
-- handle becomes the page id / name. LinkedIn /in/ profiles found on a website: the person with both names in the
-- handle gets it as linkedin_url (only when empty; the social row stays).
-- Backup: engine/state/backup/social_profiles_before_junk_cleanup.csv, people_before_junk_cleanup.csv. Safe to run twice.

delete from public.social_profiles
 where id in (153, 163, 1695, 1747, 1770, 2432, 2572, 2954, 3449, 4058, 4943, 5567, 5794, 6810, 7174, 7284, 7300, 7600, 8301, 8851, 9065, 9941, 10491, 10817, 10898, 12806, 13212, 14226, 14912, 29996, 31143, 31452, 31531, 32451, 32605, 32738, 33242, 33526, 33542, 33786, 39398, 39423, 39462, 39464, 39668, 39670, 39671, 39672, 39673, 39696, 39702, 39710)
   and handle in ('4kzwa1gveba', 'accounts', 'go.milkshake', 'howyoutubeworks', 'intent', 'share', 'wix', 'wix-com');

update public.social_profiles set handle = '100057123862979' where id = 32523 and handle = 'people';
update public.social_profiles set handle = '61559950775017' where id = 39377 and handle = 'people';
update public.social_profiles set handle = 'mhfact' where id = 39468 and handle = 'pg';

update public.people set linkedin_url = 'https://www.linkedin.com/in/raji-samprathi' where id = 45 and coalesce(linkedin_url, '') = '';   -- Raji Samprathi
update public.people set linkedin_url = 'https://www.linkedin.com/in/melindapenten' where id = 195 and coalesce(linkedin_url, '') = '';   -- Melinda Hart Penten
update public.people set linkedin_url = 'https://www.linkedin.com/in/melindapenten' where id = 217 and coalesce(linkedin_url, '') = '';   -- Melinda Hart Penten
