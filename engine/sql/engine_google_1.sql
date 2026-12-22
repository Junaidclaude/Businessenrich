-- =====================================================================================================
-- engine_google_1.sql - allow businesses.enrich_status = 'google_only' (for rows imported from business_urls.xlsx).
-- Run it yourself in the Supabase SQL editor. Safe to run twice.
--
-- IMPORTANT (Hinglish): Postgres mein ek CHECK rule "badla" nahi ja sakta, sirf hata kar dobara banaya ja sakta hai.
-- Isliye yahan rule `businesses_enrich_status_check` DROP karke turant WAHI rule ek value ('google_only') ZYADA ke
-- saath dobara banta hai, ek hi transaction mein. Koi row, column ya data delete / change nahi hota; saari purani
-- values ('', 'overture_only', ...) pehle jaisi allowed rehti hain. loader_setup.sql ne 'overture_only' bhi isi
-- tarah joda tha. Agar beech mein error aaye to poora transaction wapas (kuch nahi badalta).
-- No keys, e-mails or URLs in this file.
-- =====================================================================================================

begin;

alter table public.businesses drop constraint if exists businesses_enrich_status_check;
alter table public.businesses add constraint businesses_enrich_status_check check (enrich_status in
    ('', 'overture_only', 'google_only', 'queued', 'ok', 'no_website', 'unreachable', 'blocked_robots', 'failed'));

commit;
