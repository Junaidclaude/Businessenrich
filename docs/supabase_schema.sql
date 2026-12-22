-- =====================================================================================================
-- Business data project: Supabase (Postgres 15+) schema, version 1  (2026-12-22)
-- Design file only. UNTESTED: no Postgres was available on the machine where it was written.
-- Run ONCE on an EMPTY Supabase project (SQL editor). It creates tables only; it loads no data.
-- No keys, passwords or URLs of any project are in this file.
-- Explanation (Hinglish): design_supabase.md
-- =====================================================================================================

begin;

-- ----------------------------------------------------------------------------------------------- extensions
-- Supabase keeps extensions in the "extensions" schema.
create extension if not exists pg_trgm with schema extensions;   -- fuzzy name search / name matching
create extension if not exists postgis with schema extensions;   -- distance search (100 m merge rule, nearby)

-- ----------------------------------------------------------------------------------------------- helper
create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at := now();
    return new;
end;
$$;


-- =====================================================================================================
-- 1. CATEGORIES
-- =====================================================================================================

-- One row per final category. IDs come from category_ids.csv and never change (G = Google, O = Overture added).
create table public.final_categories (
    final_id              text primary key check (final_id ~ '^[GO][0-9]{4}$'),
    name                  text not null,
    origin                text not null check (origin in ('google_base', 'overture_added')),
    google_level          text not null default '' check (google_level in ('', 'primary', 'subcategory', 'specific')),
    google_primary        text not null default '',
    google_subcategory    text not null default '',
    overture_hierarchy    text not null default '',
    is_business_like      boolean not null default true,
    business_flag_reason  text not null default '',
    duplicate_of          text references public.final_categories (final_id) deferrable initially deferred,
    flag_note             text not null default '',
    decided_by            text not null default 'claude' check (decided_by in ('claude', 'user')),
    is_active             boolean not null default true,      -- false = ID reserved but no longer used
    created_at            timestamptz not null default now(),
    check (duplicate_of is null or duplicate_of <> final_id)
);
create index final_categories_name_trgm on public.final_categories using gin (name extensions.gin_trgm_ops);

-- Every Google row and every Overture category -> its final category (one set of rows per mapping_version,
-- e.g. '2026-12-22_v4' = category_mapping_4.csv).
create table public.category_map (
    id                     bigint generated always as identity primary key,
    mapping_version        text not null,
    source                 text not null check (source in ('google', 'overture')),
    source_id              text not null default '',            -- G-id for Google rows, '' for Overture rows
    source_category        text not null,                       -- Google name / Overture primary (e.g. 'counseling')
    source_display_name    text not null default '',
    source_level           text not null default '',            -- 'primary'/'subcategory'/'specific' or Overture level 0-5
    source_path            text not null default '',
    legacy_overture_names  text[] not null default '{}',
    final_id               text not null references public.final_categories (final_id),
    source_is_business_like boolean,
    match_type             text not null default '',            -- google_base, duplicate, exact_name, same_stems, fuzzy,
                                                                 -- added, override, via_depth3_ancestor
    matched_google_id      text not null default '',
    confidence             text not null default '' check (confidence in ('', 'high', 'medium', 'low', 'user')),
    reason                 text not null default '',
    decided_by             text not null default 'claude' check (decided_by in ('claude', 'user')),
    created_at             timestamptz not null default now()
);
create unique index category_map_uniq on public.category_map (mapping_version, source, source_category, source_id);
create index category_map_lookup on public.category_map (source, lower(source_category));
create index category_map_final on public.category_map (final_id);


-- =====================================================================================================
-- 2. GOOGLE COLLECTOR: where and what to search
-- =====================================================================================================

create table public.locations (
    id          bigint generated always as identity primary key,
    country     text not null,
    state       text not null,
    city        text not null,
    postcode    text not null,
    district    text not null default '',                -- council / county (shown and searched only)
    latitude    double precision check (latitude between -90 and 90),
    longitude   double precision check (longitude between -180 and 180),
    geog        extensions.geography(Point, 4326) generated always as (
                    case when latitude is not null and longitude is not null
                         then extensions.st_setsrid(extensions.st_makepoint(longitude, latitude), 4326)::extensions.geography
                    end) stored,
    priority    smallint not null default 2 check (priority in (1, 2, 3)),   -- 1 low, 2 normal, 3 high
    created_at  timestamptz not null default now(),
    unique (country, state, city, postcode)
);
create index locations_country_state on public.locations (country, state);
create index locations_queue on public.locations (priority desc, state, postcode, city);
create index locations_geog on public.locations using gist (geog);

-- What a keyword record is: 'KEYWORD' (searched) or a group type such as 'INDUSTRY'.
create table public.keyword_types (
    code      text primary key,
    name      text not null,
    position  smallint not null default 0
);

create table public.keywords (
    id           bigint generated always as identity primary key,
    text         text not null,                           -- keywords lower case; group names keep their case
    kind         text not null default 'KEYWORD' references public.keyword_types (code),
    parent_id    bigint references public.keywords (id) on delete restrict,
    final_category_id text references public.final_categories (final_id),   -- optional: what the keyword looks for
    priority     smallint not null default 2 check (priority in (1, 2, 3)),
    is_active    boolean not null default true,
    created_by   uuid references auth.users (id) on delete set null,
    created_at   timestamptz not null default now(),
    check (parent_id is null or parent_id <> id)
);
create unique index keywords_text_ci_uniq on public.keywords (lower(text)) where kind = 'KEYWORD';
create unique index keywords_group_ci_uniq on public.keywords (lower(text), coalesce(parent_id, 0)) where kind <> 'KEYWORD';
create index keywords_parent on public.keywords (parent_id);

-- One installed collector app. Only the SHA-256 of its key is stored, never the key.
create table public.collectors (
    id             bigint generated always as identity primary key,
    name           text not null,
    key_prefix     text not null,
    key_hash       text not null unique check (key_hash ~ '^[0-9a-f]{64}$'),
    created_by     uuid references auth.users (id) on delete set null,
    created_at     timestamptz not null default now(),
    revoked_at     timestamptz,
    paused         boolean not null default false,
    last_seen_at   timestamptz,
    app_version    text not null default '',
    machine_info   jsonb not null default '{}',
    public_ip      inet,
    state          text not null default 'idle' check (state in ('idle', 'collecting', 'resting', 'blocked', 'paused')),
    status_text    text not null default '',
    blocked_until  timestamptz
);

-- One keyword searched at one location.
create table public.tasks (
    id             bigint generated always as identity primary key,
    keyword_id     bigint not null references public.keywords (id) on delete cascade,
    location_id    bigint not null references public.locations (id) on delete cascade,
    status         text not null default 'waiting'
                   check (status in ('waiting', 'collecting', 'done', 'covered', 'failed')),
    forced         boolean not null default false,
    collector_id   bigint references public.collectors (id) on delete set null,
    claim_token    uuid,
    lease_until    timestamptz,
    attempts       smallint not null default 0 check (attempts >= 0),
    started_at     timestamptz,
    finished_at    timestamptz,
    listings       integer check (listings >= 0),
    places_new     integer check (places_new >= 0),
    websites_new   integer check (websites_new >= 0),
    full_list      boolean not null default false,
    cover_km       real,
    covered_by_id  bigint references public.tasks (id) on delete set null,
    covered_km     real,
    error_kind     text not null default '',
    last_error     text not null default '',
    updated_at     timestamptz not null default now(),
    unique (keyword_id, location_id)
);
create index tasks_keyword_status on public.tasks (keyword_id, status);
create index tasks_status_lease on public.tasks (status, lease_until);
create index tasks_collector_status on public.tasks (collector_id, status);
create index tasks_open on public.tasks (location_id, keyword_id) where status in ('waiting', 'collecting');
create index tasks_finished on public.tasks (finished_at) where finished_at is not null;

-- A location on one keyword's own "search first" list.
create table public.priority_locations (
    id           bigint generated always as identity primary key,
    keyword_id   bigint not null references public.keywords (id) on delete cascade,
    location_id  bigint not null references public.locations (id) on delete cascade,
    added_by     uuid references auth.users (id) on delete set null,
    added_at     timestamptz not null default now(),
    unique (keyword_id, location_id)
);

-- One row (id = 1): rules every collector follows.
create table public.collector_settings (
    id                    smallint primary key default 1 check (id = 1),
    zoom                  smallint not null default 12,
    cover_km              real not null default 15,
    full_list_cover_km    real not null default 3,
    full_list_at          integer not null default 100,
    max_listings          integer not null default 300,
    open_detail_pages     boolean not null default true,
    batch_min             smallint not null default 10,
    batch_max             smallint not null default 12,
    rest_minutes          smallint not null default 8,
    emails_enabled        boolean not null default true,
    email_workers         smallint not null default 9,
    email_extra_pages     smallint not null default 8,
    lease_seconds         integer not null default 180,
    heartbeat_seconds     integer not null default 30,
    max_attempts          smallint not null default 3,
    blocked_rest_minutes  integer not null default 30,
    shared_domains        text[] not null default array[
        'facebook.com', 'fb.com', 'fb.me', 'instagram.com', 'linktr.ee', 'linkedin.com',
        'twitter.com', 'x.com', 'youtube.com', 'youtu.be', 'tiktok.com', 'pinterest.com',
        'wa.me', 'whatsapp.com', 'bit.ly', 'g.page', 'goo.gl',
        'yelp.com', 'yelp.com.au', 'yellowpages.com.au', 'truelocal.com.au', 'hotfrog.com.au',
        'localsearch.com.au', 'oneflare.com.au', 'hipages.com.au', 'serviceseeking.com.au',
        'airtasker.com', 'womo.com.au', 'gumtree.com.au', 'tripadvisor.com', 'tripadvisor.com.au',
        'realestate.com.au', 'domain.com.au',
        'hotdoc.com.au', 'healthengine.com.au', 'healthshare.com.au', 'psychologytoday.com',
        'healthdirect.gov.au', 'calendly.com', 'fresha.com', 'mindbodyonline.com', 'gettimely.com',
        'squareup.com', 'opentable.com', 'opentable.com.au', 'quandoo.com.au', 'booking.com',
        'ubereats.com', 'doordash.com', 'menulog.com.au',
        'yalwa.com.au', 'au.localize123.com'
    ]::text[],
    min_app_version       text not null default '',
    latest_app_version    text not null default '',
    download_url          text not null default '',
    all_paused            boolean not null default false,
    updated_at            timestamptz not null default now()
);


-- =====================================================================================================
-- 3. MASTER DATA
-- =====================================================================================================

-- One row per website domain (emails and website checks are per domain; a chain's branches share one row).
create table public.websites (
    id                   bigint generated always as identity primary key,
    domain               text not null unique check (domain <> '' and domain = lower(domain)),
    first_source         text not null default 'google'
                         check (first_source in ('google', 'overture', 'website_crawl', 'staff')),
    emails               text[] not null default '{}',          -- only emails published on the site
    email_checking_status text,                                  -- null = not checked yet
    email_find_at        timestamptz,
    email_source_url     text not null default '',
    email_lease_until    timestamptz,
    apollo_status        text not null default '',
    org_type             text not null default ''
                         check (org_type in ('', 'nonprofit', 'government', 'private', 'individual', 'education', 'unknown')),
    org_type_confidence  text not null default '' check (org_type_confidence in ('', 'high', 'medium', 'low', 'staff')),
    org_type_evidence    text not null default '' check (length(org_type_evidence) <= 500),
    abn                  text not null default '' check (abn = '' or abn ~ '^[0-9]{11}$'),
    website_status       text not null default '' check (website_status in ('', 'live', 'down')),
    website_http_status  smallint,
    website_final_url    text not null default '',
    website_checked_at   timestamptz,
    created_at           timestamptz not null default now(),
    updated_at           timestamptz not null default now()
);
create index websites_email_unchecked on public.websites (created_at desc, id desc) where email_checking_status is null;
create index websites_emails on public.websites using gin (emails);

-- THE master table: one row per business, whichever source found it.
create table public.businesses (
    id                  bigint generated always as identity primary key,
    source              text not null check (source in ('google', 'overture', 'both')),
    google_place_key    text unique,                 -- Google's listing id (0x...:0x...); null for Overture-only rows
    overture_id         text,                        -- Overture GERS id; null for Google-only rows
    -- name and category
    name                text not null default '',
    google_category     text not null default '',
    overture_category   text not null default '',    -- Overture primary, e.g. 'counseling'
    final_category_id   text references public.final_categories (final_id),
    -- contact
    phone               text not null default '',    -- as shown
    phone_e164          text not null default '' check (phone_e164 = '' or phone_e164 ~ '^\+[0-9]{6,15}$'),
    other_phones        text[] not null default '{}', -- E.164 too
    email               text not null default '',    -- main published email of this business
    emails              text[] not null default '{}',
    website_url         text not null default '',
    domain              text not null default '' check (domain = lower(domain)),
    website_id          bigint references public.websites (id) on delete set null,   -- null if no site / shared domain
    other_websites      text[] not null default '{}',
    -- address and location
    address             text not null default '',
    suburb              text not null default '',
    state               text not null default '',
    postcode            text not null default '',
    country             text not null default 'AU',
    latitude            double precision check (latitude between -90 and 90),
    longitude           double precision check (longitude between -180 and 180),
    geog                extensions.geography(Point, 4326) generated always as (
                            case when latitude is not null and longitude is not null
                                 then extensions.st_setsrid(extensions.st_makepoint(longitude, latitude), 4326)::extensions.geography
                            end) stored,
    plus_code           text not null default '',
    -- Google listing details
    maps_url            text not null default '',
    rating              numeric(2, 1) check (rating between 0 and 5),
    review_count        integer check (review_count >= 0),
    price_level         text not null default '',
    hours               text not null default '',    -- "Monday: 9 am-5 pm | Tuesday: ..."
    about               text not null default '',
    business_status     text not null default '',    -- '' open, 'Permanently closed', 'Temporarily closed'
    details_status      text not null default '' check (details_status in ('', 'ok', 'partial', 'failed', 'n/a')),
    details_at          timestamptz,
    -- what kind of organisation, from the listing alone (the website's own check is on websites)
    org_type            text not null default ''
                        check (org_type in ('', 'nonprofit', 'government', 'private', 'individual', 'education', 'unknown')),
    org_type_confidence text not null default '' check (org_type_confidence in ('', 'high', 'medium', 'low', 'staff')),
    org_type_evidence   text not null default '' check (length(org_type_evidence) <= 500),
    abn                 text not null default '' check (abn = '' or abn ~ '^[0-9]{11}$'),
    -- enrichment (our own polite website crawl)
    enrich_status       text not null default ''
                        check (enrich_status in ('', 'queued', 'ok', 'no_website', 'unreachable', 'blocked_robots', 'failed')),
    enriched_at         timestamptz,
    -- bookkeeping
    first_task_id       bigint references public.tasks (id) on delete set null,
    first_found_at      timestamptz not null default now(),
    last_seen_at        timestamptz not null default now(),
    merged_into_id      bigint references public.businesses (id) on delete set null,   -- set = merged away (see business_merges)
    created_at          timestamptz not null default now(),
    updated_at          timestamptz not null default now(),
    -- the source flag must match the ids
    constraint businesses_source_ids check (
        (source = 'google'   and google_place_key is not null and overture_id is null) or
        (source = 'overture' and overture_id is not null and google_place_key is null) or
        (source = 'both'     and google_place_key is not null and overture_id is not null)),
    constraint businesses_not_own_parent check (merged_into_id is null or merged_into_id <> id)
);
-- An Overture id once among the rows still in use (a merged-away Overture row keeps its id for undo).
-- Upsert with: ON CONFLICT (overture_id) WHERE merged_into_id IS NULL
create unique index businesses_overture_id_uniq on public.businesses (overture_id)
    where overture_id is not null and merged_into_id is null;
-- phone search / phone matching
create index businesses_phone on public.businesses (phone_e164) where phone_e164 <> '';
create index businesses_other_phones on public.businesses using gin (other_phones);
-- domain search / domain matching
create index businesses_domain on public.businesses (domain) where domain <> '';
create index businesses_website on public.businesses (website_id);
-- location search
create index businesses_geog on public.businesses using gist (geog);
create index businesses_state_postcode on public.businesses (state, postcode);
create index businesses_suburb on public.businesses (lower(suburb));
-- name search / name + 100 m matching
create index businesses_name_trgm on public.businesses using gin (name extensions.gin_trgm_ops);
-- work lists
create index businesses_final_category on public.businesses (final_category_id);
create index businesses_source on public.businesses (source) where merged_into_id is null;
create index businesses_enrich_todo on public.businesses (id) where enrich_status in ('', 'queued');
create index businesses_merged_into on public.businesses (merged_into_id) where merged_into_id is not null;

-- Every keyword whose search found the business.
create table public.business_keywords (
    id           bigint generated always as identity primary key,
    business_id  bigint not null references public.businesses (id) on delete cascade,
    keyword_id   bigint not null references public.keywords (id) on delete cascade,
    task_id      bigint references public.tasks (id) on delete set null,
    distance_km  real,
    position     integer,
    found_at     timestamptz not null default now(),
    unique (business_id, keyword_id)
);
create index business_keywords_keyword on public.business_keywords (keyword_id);


-- =====================================================================================================
-- 4. WHERE DATA CAME FROM
-- =====================================================================================================

-- The original row, as each source gave it (one per source id per release).
create table public.source_records (
    id             bigint generated always as identity primary key,
    source         text not null check (source in ('google', 'overture', 'website_crawl', 'staff')),
    source_id      text not null,                     -- place_key / Overture id / page URL
    release        text not null default '',          -- e.g. Overture '2026-09-23.0'
    business_id    bigint references public.businesses (id) on delete set null,
    raw            jsonb not null,
    content_hash   text not null default '',
    license_note   text not null default '',          -- attribution / licence the source asks for
    fetched_at     timestamptz not null default now(),
    unique (source, source_id, release)
);
create index source_records_business on public.source_records (business_id);

-- Which value of which field came from which source (all values kept; businesses holds the chosen one).
create table public.field_sources (
    id                bigint generated always as identity primary key,
    business_id       bigint not null references public.businesses (id) on delete cascade,
    field             text not null,                  -- name, phone, email, website, address, category, hours ...
    value             text not null,
    source            text not null check (source in ('google', 'overture', 'website_crawl', 'staff')),
    source_id         text not null default '',
    source_record_id  bigint references public.source_records (id) on delete set null,
    is_current        boolean not null default false, -- true = this value is the one shown on businesses
    collected_at      timestamptz not null default now()
);
create unique index field_sources_uniq on public.field_sources (business_id, field, source, md5(value));
create index field_sources_business_field on public.field_sources (business_id, field);


-- =====================================================================================================
-- 5. PEOPLE AND SOCIAL PROFILES
-- =====================================================================================================

create table public.people (
    id            bigint generated always as identity primary key,
    business_id   bigint not null references public.businesses (id) on delete cascade,
    website_id    bigint references public.websites (id) on delete set null,
    name          text not null,
    role          text not null default 'unknown',   -- 'owner' etc. only when the page says so
    role_text     text not null default '',          -- the words on the page the role came from
    email         text,
    email_label   text check (email_label in ('published', 'inferred')),
    evidence_url  text not null default '',          -- page where the name / email was seen
    source        text not null check (source in ('website_crawl', 'overture', 'google', 'staff')),
    confidence    text not null default 'medium' check (confidence in ('high', 'medium', 'low')),
    linkedin_url  text not null default '',          -- URL only, as linked on the business's own site; never fetched
    found_at      timestamptz not null default now(),
    last_seen_at  timestamptz not null default now(),
    constraint people_email_needs_label check (email is null or email_label is not null),
    constraint people_published_needs_evidence check (email_label is distinct from 'published' or evidence_url <> '')
);
create unique index people_uniq on public.people (business_id, lower(name), coalesce(lower(email), ''));
create index people_email on public.people (lower(email)) where email is not null;

-- Social profiles a business has. LinkedIn (and every platform): URL only, never scraped.
create table public.social_profiles (
    id           bigint generated always as identity primary key,
    business_id  bigint references public.businesses (id) on delete cascade,
    website_id   bigint references public.websites (id) on delete cascade,
    platform     text not null check (platform in ('facebook', 'instagram', 'linkedin', 'x', 'youtube', 'tiktok',
                                                   'pinterest', 'threads', 'other')),
    kind         text not null default 'page' check (kind in ('page', 'company', 'person')),   -- LinkedIn /company/ = company
    handle       text not null check (handle = lower(handle)),
    url          text not null,                     -- canonical address
    source       text not null default 'website_crawl' check (source in ('website_crawl', 'overture', 'google', 'staff')),
    source_url   text not null default '',          -- page that linked to it
    found_at     timestamptz not null default now(),
    seen_at      timestamptz not null default now(),
    constraint social_profiles_owner check (business_id is not null or website_id is not null)
);
create unique index social_profiles_business_uniq on public.social_profiles (business_id, platform, handle)
    where business_id is not null;
create unique index social_profiles_website_uniq on public.social_profiles (website_id, platform, handle)
    where website_id is not null;
create index social_profiles_platform_handle on public.social_profiles (platform, handle);
create index social_profiles_url on public.social_profiles (url);


-- =====================================================================================================
-- 6. MERGES (every merge recorded, so it can be undone)
-- =====================================================================================================

create table public.business_merges (
    id              bigint generated always as identity primary key,
    survivor_id     bigint not null references public.businesses (id) on delete restrict,   -- the Google row
    merged_id       bigint not null references public.businesses (id) on delete restrict,   -- the row merged away
    method          text not null check (method in ('phone', 'domain', 'name_geo', 'manual')),
    score           real,
    distance_m      real,
    status          text not null default 'review'
                    check (status in ('review', 'auto', 'accepted', 'rejected', 'undone')),
    survivor_before jsonb,                          -- copy of the survivor row before the merge
    merged_before   jsonb,                          -- copy of the merged row before the merge
    moved           jsonb not null default '{}',    -- ids moved: {"people": [...], "social_profiles": [...], "field_sources": [...]}
    note            text not null default '',
    decided_by      uuid references auth.users (id) on delete set null,
    decided_at      timestamptz,
    undone_by       uuid references auth.users (id) on delete set null,
    undone_at       timestamptz,
    created_at      timestamptz not null default now(),
    constraint business_merges_two_rows check (survivor_id <> merged_id)
);
-- a row is merged into at most one survivor at a time
create unique index business_merges_one_active on public.business_merges (merged_id) where status in ('auto', 'accepted');
create index business_merges_survivor on public.business_merges (survivor_id);
create index business_merges_review on public.business_merges (created_at) where status = 'review';


-- =====================================================================================================
-- 7. updated_at triggers
-- =====================================================================================================
create trigger set_updated_at before update on public.businesses
    for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.websites
    for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.tasks
    for each row execute function public.set_updated_at();
create trigger set_updated_at before update on public.collector_settings
    for each row execute function public.set_updated_at();


-- =====================================================================================================
-- 8. ROW LEVEL SECURITY: logged-in users may READ; nobody may write through the public API.
--    Writes come from server-side code using Supabase's service role (it skips RLS). Keep that key
--    out of this file, out of git, and off the collectors' own computers (see design_supabase.md).
-- =====================================================================================================
do $$
declare
    t text;
begin
    foreach t in array array[
        'final_categories', 'category_map',
        'locations', 'keyword_types', 'keywords', 'collectors', 'tasks', 'priority_locations', 'collector_settings',
        'websites', 'businesses', 'business_keywords',
        'source_records', 'field_sources',
        'people', 'social_profiles',
        'business_merges'
    ]
    loop
        execute format('alter table public.%I enable row level security', t);
        execute format('revoke all on table public.%I from anon', t);
        execute format('revoke insert, update, delete, truncate on table public.%I from authenticated', t);
        execute format('grant select on table public.%I to authenticated', t);
        execute format('create policy %I on public.%I for select to authenticated using (true)', t || '_read_logged_in', t);
    end loop;
end
$$;

-- collectors.key_hash and public_ip are not for every logged-in user: hide those two columns.
revoke select on table public.collectors from authenticated;
grant select (id, name, key_prefix, created_by, created_at, revoked_at, paused, last_seen_at, app_version,
              machine_info, state, status_text, blocked_until)
    on table public.collectors to authenticated;

commit;

-- =====================================================================================================
-- NOT RUN (no data loaded yet). Starter rows the collector needs, for later:
--   insert into public.keyword_types (code, name, position) values ('INDUSTRY', 'Industry', 0), ('KEYWORD', 'Keyword', 1);
--   insert into public.collector_settings (id) values (1);
-- =====================================================================================================
