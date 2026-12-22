-- =====================================================================================================
-- web/suggested_indexes.sql - OPTIONAL speed-ups for the viewer. NOT applied. Nothing here is needed for
-- ~21,600 rows; it starts to matter with hundreds of thousands of businesses (all states).
-- Run each statement on its own in the Supabase SQL editor ("concurrently" cannot run inside a transaction).
-- UNTESTED.
-- =====================================================================================================

-- 1. The main list: rows still in use, sorted by name (then id) and read 50 at a time.
create index concurrently if not exists businesses_active_name_id
    on public.businesses (name, id) where merged_into_id is null;

-- 2. The default view ("business-like only"), same order.
create index concurrently if not exists businesses_active_bizlike_name_id
    on public.businesses (name, id) where merged_into_id is null and is_business_like;

-- Already in docs/supabase_schema.sql and used by the viewer (no action needed):
--   businesses_name_trgm (name search), businesses_state_postcode (state filter),
--   businesses_source (source filter), businesses_final_category (category filter),
--   field_sources_business_field, social_profiles_business_uniq, people_uniq (side panel).

-- 3. Later, for very large tables: exact counts get slow. Then switch the viewer to estimated counts
--    (supabase-js: { count: "estimated" }) instead of adding indexes.
