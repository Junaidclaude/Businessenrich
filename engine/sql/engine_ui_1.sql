-- engine_ui_1.sql  (PLAN_V2 U2: Dashboard numbers in one call)
--
-- Sirf naya function (read-only, SECURITY INVOKER = user ki apni RLS read rights). Koi table change nahi.
-- app_dashboard() -> jsonb: totals, per source, contact coverage, per state, top keywords, coverage, last 7 days.

create or replace function public.app_dashboard()
returns jsonb
language sql stable
security invoker
set search_path = ''
as $$
    with b as (
        select b.id, b.source, b.country, b.state, b.created_at,
               (b.email <> '' or cardinality(coalesce(b.emails, '{}')) > 0) as has_email,
               (b.phone <> '') as has_phone, (b.website_url <> '') as has_web
        from public.businesses b
        where b.merged_into_id is null
    ), p as (
        select pe.business_id, count(*) as n, count(*) filter (where pe.email <> '') as with_email
        from public.people pe group by pe.business_id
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
$$;

revoke all on function public.app_dashboard() from public, anon;
grant execute on function public.app_dashboard() to authenticated, service_role;

notify pgrst, 'reload schema';
