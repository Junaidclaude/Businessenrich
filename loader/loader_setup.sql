-- =====================================================================================================
-- loader_setup.sql - run ONCE in the Supabase SQL editor, AFTER docs/supabase_schema.sql and BEFORE
--   python loader/load_to_supabase.py --apply
-- What it adds (nothing is dropped except one check rule, which is re-created wider):
--   1. businesses.is_business_like   (the Overture place flag; the schema had no column for it)
--   2. enrich_status may also be 'overture_only'
--   3. field_sources.note            (e.g. "real_source=meta")
--   4. four loader functions. The REST API cannot upsert against partial / expression unique indexes
--      (businesses.overture_id, social_profiles, field_sources), so these do INSERT ... ON CONFLICT in the
--      database. SECURITY INVOKER (run with the caller's rights) and callable ONLY by service_role.
-- Re-running this file is safe. No keys or project URLs are in this file.
-- UNTESTED (no Postgres on the machine where it was written).
-- =====================================================================================================

begin;

-- 1. business-like flag per business
alter table public.businesses add column if not exists is_business_like boolean;
create index if not exists businesses_business_like on public.businesses (is_business_like) where merged_into_id is null;

-- 2. allow enrich_status = 'overture_only'
alter table public.businesses drop constraint if exists businesses_enrich_status_check;
alter table public.businesses add constraint businesses_enrich_status_check check (enrich_status in
    ('', 'overture_only', 'queued', 'ok', 'no_website', 'unreachable', 'blocked_robots', 'failed'));

-- 3. note on field_sources
alter table public.field_sources add column if not exists note text not null default '';

-- 4a. businesses: insert new Overture rows, update existing Overture-only rows (rows already merged with a
--     Google row, source 'both', are NOT overwritten).
create or replace function public.loader_upsert_businesses(rows jsonb)
returns integer
language sql
set search_path = ''
as $$
    with ins as (
        insert into public.businesses as b
            (source, overture_id, name, overture_category, final_category_id, is_business_like,
             phone, phone_e164, other_phones, email, emails, website_url, domain, other_websites,
             address, suburb, state, postcode, country, latitude, longitude,
             business_status, details_status, enrich_status)
        select r.source, r.overture_id, r.name, r.overture_category, r.final_category_id, r.is_business_like,
               r.phone, r.phone_e164, coalesce(r.other_phones, '{}'), r.email, coalesce(r.emails, '{}'),
               r.website_url, r.domain, coalesce(r.other_websites, '{}'),
               r.address, r.suburb, r.state, r.postcode, r.country, r.latitude, r.longitude,
               r.business_status, r.details_status, r.enrich_status
        from jsonb_populate_recordset(null::public.businesses, rows) as r
        on conflict (overture_id) where overture_id is not null and merged_into_id is null
        do update set
            name = excluded.name, overture_category = excluded.overture_category,
            final_category_id = excluded.final_category_id, is_business_like = excluded.is_business_like,
            phone = excluded.phone, phone_e164 = excluded.phone_e164, other_phones = excluded.other_phones,
            email = excluded.email, emails = excluded.emails, website_url = excluded.website_url,
            domain = excluded.domain, other_websites = excluded.other_websites,
            address = excluded.address, suburb = excluded.suburb, state = excluded.state,
            postcode = excluded.postcode, country = excluded.country,
            latitude = excluded.latitude, longitude = excluded.longitude,
            business_status = excluded.business_status, last_seen_at = now()
        where b.source = 'overture'
        returning 1
    )
    select count(*)::integer from ins;
$$;

-- 4b. field_sources (unique on business, field, source, md5(value))
create or replace function public.loader_upsert_field_sources(rows jsonb)
returns integer
language sql
set search_path = ''
as $$
    with ins as (
        insert into public.field_sources as f
            (business_id, field, value, source, source_id, source_record_id, is_current, note)
        select r.business_id, r.field, r.value, r.source, coalesce(r.source_id, ''), r.source_record_id,
               coalesce(r.is_current, false), coalesce(r.note, '')
        from jsonb_populate_recordset(null::public.field_sources, rows) as r
        on conflict (business_id, field, source, md5(value))
        do update set source_id = excluded.source_id, source_record_id = excluded.source_record_id,
                      is_current = excluded.is_current, note = excluded.note, collected_at = now()
        returning 1
    )
    select count(*)::integer from ins;
$$;

-- 4c. social_profiles of a business (unique on business, platform, handle)
create or replace function public.loader_upsert_social_profiles(rows jsonb)
returns integer
language sql
set search_path = ''
as $$
    with ins as (
        insert into public.social_profiles as s
            (business_id, platform, kind, handle, url, source, source_url)
        select r.business_id, r.platform, coalesce(r.kind, 'page'), r.handle, r.url, r.source,
               coalesce(r.source_url, '')
        from jsonb_populate_recordset(null::public.social_profiles, rows) as r
        on conflict (business_id, platform, handle) where business_id is not null
        do update set url = excluded.url, kind = excluded.kind, seen_at = now()
        returning 1
    )
    select count(*)::integer from ins;
$$;

-- 4d. database size in MB (Free plan limit: 500 MB)
create or replace function public.loader_db_size_mb()
returns numeric
language sql
set search_path = ''
as $$
    select round(pg_catalog.pg_database_size(pg_catalog.current_database()) / 1024.0 / 1024.0, 1);
$$;

-- only the service role (the local loader) may call these
revoke all on function public.loader_upsert_businesses(jsonb) from public, anon, authenticated;
revoke all on function public.loader_upsert_field_sources(jsonb) from public, anon, authenticated;
revoke all on function public.loader_upsert_social_profiles(jsonb) from public, anon, authenticated;
revoke all on function public.loader_db_size_mb() from public, anon, authenticated;
grant execute on function public.loader_upsert_businesses(jsonb) to service_role;
grant execute on function public.loader_upsert_field_sources(jsonb) to service_role;
grant execute on function public.loader_upsert_social_profiles(jsonb) to service_role;
grant execute on function public.loader_db_size_mb() to service_role;

commit;
