-- people_p2_2.sql : P2b duplicate people + counts. ADDITIVE: one new column; two functions re-created with ONE change each.
-- 1. people.duplicate_of: set on the extra copies of the same person at the same company (people_dedupe.py).
--    The copy row is KEPT (only marked); the app shows the main row and lists the other spellings under it.
-- 2. app_dashboard() and engine_refresh_keyword_stats(): count only real people
--    (is_person and duplicate_of is null). Old versions saved in functions_before_people_p2_2_233311.sql.
alter table public.people add column if not exists duplicate_of bigint references public.people(id) on delete set null;
create index if not exists people_duplicate_of on public.people (duplicate_of) where duplicate_of is not null;

CREATE OR REPLACE FUNCTION public.app_dashboard()
 RETURNS jsonb
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
    with b as (
        select b.id, b.source, b.country, b.state, b.created_at,
               (b.email <> '' or cardinality(coalesce(b.emails, '{}')) > 0) as has_email,
               (b.phone <> '') as has_phone, (b.website_url <> '') as has_web
        from public.businesses b
        where b.merged_into_id is null
    ), p as (
        select pe.business_id, count(*) as n, count(*) filter (where pe.email <> '') as with_email
        from public.people pe where pe.is_person and pe.duplicate_of is null group by pe.business_id
    ), s as (
        select distinct sp.business_id from public.social_profiles sp where sp.business_id is not null
    )
    select jsonb_build_object(
        'companies', (select count(*) from b),
        'by_source', (select jsonb_object_agg(source, n) from (select source, count(*) n from b group by source) x),
        'merged_away', (select count(*) from public.businesses where merged_into_id is not null),
        'with_email', (select count(*) from b where has_email),
        'with_phone', (select count(*) from b where has_phone),
        'with_website', (select count(*) from b where has_web),
        'with_social', (select count(*) from b join s on s.business_id = b.id),
        'with_people', (select count(*) from b join p on p.business_id = b.id),
        'people', (select coalesce(sum(n), 0) from p),
        'people_with_email', (select coalesce(sum(with_email), 0) from p),
        'new_7d', (select count(*) from b where created_at > now() - interval '7 days'),
        'by_state', (select coalesce(jsonb_agg(x order by x.companies desc), '[]') from (
            select b.country, coalesce(nullif(b.state, ''), '(none)') as state, count(*) as companies,
                   count(*) filter (where b.source = 'google') as google,
                   count(*) filter (where b.source = 'overture') as overture,
                   count(*) filter (where b.source = 'both') as both,
                   count(*) filter (where b.has_email) as with_email,
                   coalesce(sum(p.n), 0) as people
            from b left join p on p.business_id = b.id
            group by 1, 2) x),
        'top_keywords', (select coalesce(jsonb_agg(x), '[]') from (
            select keyword_id, keyword, google_rows, overture_rows, google_done, google_covered
            from public.keyword_summary
            where google_rows > 0 or overture_rows > 0
            order by google_rows + overture_rows desc, keyword limit 8) x),
        'locations', (select count(*) from public.locations),
        'overture_done', (select count(*) from public.location_stats where overture_release is not null),
        'google_searched', (select count(distinct location_id) from public.tasks where status = 'done'),
        'google_covered', (select count(distinct location_id) from public.tasks where status = 'covered')
    );
$function$
;

CREATE OR REPLACE FUNCTION public.engine_refresh_keyword_stats(p_keyword_id bigint)
 RETURNS integer
 LANGUAGE sql
 SET search_path TO ''
AS $function$
    with agg as (
        select b.location_id,
               count(*)::integer                                       as google_rows,
               (count(*) filter (where b.source = 'both'))::integer   as matched,
               (count(*) filter (where b.email <> ''))::integer       as with_email,
               coalesce(sum(pc.n), 0)::integer                         as people
        from public.business_keywords bk
        join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
        left join lateral (select count(*) as n from public.people p where p.business_id = b.id and p.is_person and p.duplicate_of is null) pc on true
        where bk.keyword_id = p_keyword_id and bk.match_via = 'google_search' and b.location_id is not null
        group by b.location_id
    ), up as (
        insert into public.keyword_location_stats as s
            (keyword_id, location_id, google_rows, matched, with_email, people, updated_at)
        select p_keyword_id, a.location_id, a.google_rows, a.matched, a.with_email, a.people, now()
        from agg a
        on conflict (keyword_id, location_id) do update
            set google_rows = excluded.google_rows, matched = excluded.matched,
                with_email = excluded.with_email, people = excluded.people, updated_at = now()
            where (s.google_rows, s.matched, s.with_email, s.people)
                  is distinct from (excluded.google_rows, excluded.matched, excluded.with_email, excluded.people)
        returning 1
    ), zero as (
        update public.keyword_location_stats s
           set google_rows = 0, matched = 0, with_email = 0, people = 0, updated_at = now()
         where s.keyword_id = p_keyword_id and s.google_rows <> 0
           and not exists (select 1 from agg a where a.location_id = s.location_id)
        returning 1
    )
    select ((select count(*) from up) + (select count(*) from zero))::integer;
$function$
;

notify pgrst, 'reload schema';
