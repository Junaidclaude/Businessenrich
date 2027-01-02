-- domains_1.sql: the Domains view (web /domains). One row per unique company domain, with how many branches
-- (branches of one company share a domain, e.g. several shops on shop.com.au), how many people and how many have an email.
-- ADDITIVE: one read-only function. No table, row or column is changed. Businesses without a domain are left out
-- (they stay on the Companies page); email formats are read separately by the page (email_formats, by domain).

create or replace function public.domains_page(p_q text default '', p_limit int default 25, p_offset int default 0)
returns table (domain text, branches bigint, people bigint, with_email bigint, sample_name text, total bigint)
language sql
stable
security invoker
set search_path = ''
as $$
    with g as (
        select b.domain,
               count(distinct b.id)                                              as branches,
               count(p.id)                                                       as people,
               count(p.id) filter (where coalesce(p.email, '') <> '')            as with_email,
               -- a name to show: prefer a branch that has a website, then the shortest name
               (array_agg(b.name order by (coalesce(b.website_url, '') = ''), length(b.name), b.name))[1] as sample_name
        from public.businesses b
        left join public.people p on p.business_id = b.id
        where coalesce(b.domain, '') <> ''
          and (coalesce(p_q, '') = '' or b.domain ilike '%' || p_q || '%' or b.name ilike '%' || p_q || '%')
        group by b.domain
    )
    select g.domain, g.branches, g.people, g.with_email, g.sample_name, count(*) over () as total
    from g
    order by g.people desc, g.branches desc, g.domain
    limit greatest(1, least(p_limit, 200)) offset greatest(0, p_offset);
$$;
revoke all on function public.domains_page(text, int, int) from public, anon;
grant execute on function public.domains_page(text, int, int) to authenticated, service_role;
