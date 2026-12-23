-- category_4.sql : Google category -> our category, fully automatic (nobody has to choose)
-- Add-only, safe to run twice. Nothing is deleted. Needs category_1/2/3.sql.
--
-- For every Google category text (what Google says on the business page):
--   1. the same category exists (admin choice > google map > overture map > same name)      -> use it
--   2. else a NEW category with Google's name is made in the best place:
--        a. next to a shorter name that exists   ("Child psychologist" -> next to Psychologist)
--        b. in the Sub where Overture put most of these same businesses
--        c. in the Sub that the words of the name fit best (a rare word counts more; Overture's full list too)
--        d. in the Main where Overture put these businesses / that the words fit -> a new Sub there
--        e. nothing fits -> a new Main
--      Texts with digits (an address, not a category) are skipped.
--   3. an own search word (e.g. "mental health") gets a default category when its keyword profile and the
--      businesses it found agree on the same one.
-- Every new category is also a keyword (keyword = category). Every choice is in category_map
-- (mapping_version 'auto', decided_by 'claude', reason = why); an admin choice on the page still wins.

-- 1) the match function: label automatic rows 'auto'
create or replace function public.google_category_match(p_cat text)
returns table (final_id text, method text)
language sql
stable
set search_path = ''
as $$
    with k as (
        select nullif(btrim(p_cat), '') as c,
               btrim(regexp_replace(lower(btrim(coalesce(p_cat, ''))), '[^a-z0-9]+', '_', 'g'), '_') as snake
    ), hits as (
        select coalesce(f.duplicate_of, m.final_id) as final_id,
               case when m.decided_by = 'user' then 'admin choice'
                    when m.mapping_version = 'auto' then 'auto' else 'google map' end as method,
               case when m.decided_by = 'user' then 1 else 2 end as rnk,
               m.created_at as at
        from k
        join public.category_map m on m.source = 'google' and lower(m.source_category) = lower(k.c)
        join public.final_categories f on f.final_id = m.final_id
        union all
        select m.final_id, 'overture map', 3, m.created_at
        from k
        join public.category_map m
          on m.source = 'overture'
         and (m.source_category = k.snake
              or lower(m.source_display_name) = lower(k.c)
              or k.snake = any (m.legacy_overture_names))
        join public.final_categories f on f.final_id = m.final_id and f.is_active and f.duplicate_of is null
        union all
        select f.final_id, 'same name', 4, f.created_at
        from k
        join public.final_categories f on lower(f.name) = lower(k.c) and f.is_active and f.duplicate_of is null
    )
    select h.final_id, h.method
    from hits h
    where h.final_id is not null
    order by h.rnk, h.at desc, h.final_id
    limit 1;
$$;

-- 2) add_category can also make a new Main (p_parent_key = '')
create or replace function public.add_category(p_parent_key text, p_name text)
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_name text := regexp_replace(btrim(coalesce(p_name, '')), '\s+', ' ', 'g');
    v_key  text := btrim(coalesce(p_parent_key, ''));
    v_par  public.final_categories%rowtype;
    v_path text;
    v_lvl  integer;
    v_id   text;
    v_seg  text;
    v_kw   bigint;
    v_dup  text;
    v_note text := '';
begin
    if not public.collect_may_write() then
        raise exception 'add_category: admins only';
    end if;
    if length(v_name) < 2 or length(v_name) > 80 then
        raise exception 'add_category: the name must be 2 to 80 characters';
    end if;
    select c.final_id || ' ' || c.name into v_dup
    from public.final_categories c
    where c.is_active and c.duplicate_of is null and lower(c.name) = lower(v_name)
    limit 1;
    if v_dup is not null then
        raise exception 'add_category: this category exists already (%) - pick it instead', v_dup;
    end if;

    perform pg_catalog.pg_advisory_xact_lock(4242002);                -- one new id at a time

    if v_key = '' then                                               -- a new Main (level 1)
        v_seg := btrim(regexp_replace(lower(v_name), '[^a-z0-9]+', '_', 'g'), '_');
        if v_seg = '' then
            raise exception 'add_category: the name needs letters or digits';
        end if;
        if exists (select 1 from public.final_categories c where c.overture_hierarchy = v_seg) then
            raise exception 'add_category: a Main % exists already', v_name;
        end if;
        select 'O' || lpad((coalesce(max(substr(c.final_id, 2)::integer), 0) + 1)::text, 4, '0') into v_id
        from public.final_categories c where c.final_id like 'O%';
        insert into public.final_categories (final_id, name, origin, overture_hierarchy, decided_by, flag_note)
        values (v_id, v_name, 'overture_added', v_seg, 'user', 'added on the Categories page');
    elsif v_key like 'g:%' then
        select c.* into v_par from public.final_categories c
        where c.final_id = substr(v_key, 3) and c.origin = 'google_base' and c.is_active and c.duplicate_of is null
          and c.tree_merged_into is null;                              -- a merged Main is not in the list any more
        if v_par.final_id is null or v_par.google_level not in ('primary', 'subcategory') then
            raise exception 'add_category: a new category can only go under a Main or Sub category (%)', v_key;
        end if;
        select 'G' || lpad((coalesce(max(substr(c.final_id, 2)::integer), 0) + 1)::text, 4, '0') into v_id
        from public.final_categories c where c.final_id like 'G%';
        insert into public.final_categories (final_id, name, origin, google_level, google_primary, google_subcategory,
                                             decided_by, flag_note)
        values (v_id, v_name, 'google_base',
                case v_par.google_level when 'primary' then 'subcategory' else 'specific' end,
                case v_par.google_level when 'primary' then v_par.name else v_par.google_primary end,
                case v_par.google_level when 'primary' then v_name else v_par.name end,
                'user', 'added on the Categories page');
    elsif v_key like 'o:%' then
        v_path := substr(v_key, 3);
        v_lvl := cardinality(string_to_array(v_path, ' > '));
        if v_lvl not in (1, 2) or not exists (
               select 1 from public.final_categories c
               where c.origin = 'overture_added' and c.is_active and c.duplicate_of is null
                 and (c.overture_hierarchy = v_path or c.overture_hierarchy like v_path || ' > %')) then
            raise exception 'add_category: a new category can only go under a Main or Sub category (%)', v_key;
        end if;
        v_seg := btrim(regexp_replace(lower(v_name), '[^a-z0-9]+', '_', 'g'), '_');
        if v_seg = '' then
            raise exception 'add_category: the name needs letters or digits';
        end if;
        if exists (select 1 from public.final_categories c where c.overture_hierarchy = v_path || ' > ' || v_seg) then
            raise exception 'add_category: % exists already under this category', v_name;
        end if;
        select 'O' || lpad((coalesce(max(substr(c.final_id, 2)::integer), 0) + 1)::text, 4, '0') into v_id
        from public.final_categories c where c.final_id like 'O%';
        insert into public.final_categories (final_id, name, origin, overture_hierarchy, decided_by, flag_note)
        values (v_id, v_name, 'overture_added', v_path || ' > ' || v_seg, 'user', 'added on the Categories page');
    else
        raise exception 'add_category: unknown parent %', v_key;
    end if;

    -- keyword = category: the new category can be searched on Google like every other one
    if exists (select 1 from public.keywords k where k.kind = 'KEYWORD' and lower(k.text) = lower(v_name)) then
        v_note := 'a keyword with this text exists already; it was left as it is';
    else
        insert into public.keywords (text, kind, final_category_id, priority, is_active, created_by)
        values (lower(v_name), 'KEYWORD', v_id, 2, true, (select auth.uid()))
        returning id into v_kw;
    end if;

    return jsonb_build_object('final_id', v_id, 'name', v_name, 'keyword_id', v_kw, 'note', v_note);
end;
$$;

-- 3) where would a new category for this Google text go? (reads only)
create or replace function public.google_category_plan(p_cat text)
returns table (action text, final_id text, parent_key text, new_level smallint, reason text)
language plpgsql
stable
set search_path = ''
as $$
declare
    g text := regexp_replace(btrim(coalesce(p_cat, '')), '\s+', ' ', 'g');
    w text[];
    i integer;
    sfx text;
    m record;
    r record;
    generic text[] := array['service', 'services', 'center', 'centre', 'store', 'shop', 'shops', 'stores', 'company',
                            'organization', 'organisation', 'clinic', 'office', 'supplier', 'agency', 'business',
                            'program', 'association', 'with', 'from', 'and', 'the', 'for', 'worker', 'workers',
                            'instructor', 'specialist', 'provider', 'facility', 'place'];
begin
    if g = '' or g ~ '[0-9]' or length(g) > 60 then
        return query select 'skip'::text, null::text, null::text, null::smallint, 'not a category (digits, or too long)'::text;
        return;
    end if;

    -- 1. the same category exists
    select * into m from public.google_category_match(g);
    if m.final_id is not null then
        return query select 'use'::text, m.final_id, null::text, null::smallint, m.method;
        return;
    end if;

    -- 2. a shorter name exists ("Child psychologist" -> Psychologist): new category next to it
    w := string_to_array(lower(g), ' ');
    for i in 2 .. coalesce(array_length(w, 1), 0) loop
        sfx := array_to_string(w[i:], ' ');
        continue when i = array_length(w, 1) and (sfx = any (generic) or length(sfx) < 4);
        select * into m from public.google_category_match(sfx);
        if m.final_id is not null then
            select p.level, p.node_key, p.group_key, p.main_key, c.name into r
            from public.category_place() p join public.final_categories c on c.final_id = p.final_id
            where p.final_id = m.final_id;
            if r.level is not null then
                return query select 'new'::text, null::text,
                       case r.level when 3 then r.group_key when 2 then r.node_key else r.main_key end,
                       (case r.level when 1 then 2 else 3 end)::smallint,
                       'like "' || sfx || '" (' || r.name || ')';
                return;
            end if;
        end if;
    end loop;

    -- 3-7. the category Overture gave the same businesses, then the words of the name
    --      (a word that fits few categories counts more than a common one; Overture's full list is used too)
    return query
    with p as (
        select * from public.category_place() where shown
    ), so as (
        select p.final_id, case p.level when 3 then p.group_key when 2 then p.node_key end as sub_key, p.main_key
        from p
    ), psub as (                                   -- Overture path "l1 > l2" -> its Sub node in the one list
        select distinct on (x.path2) x.path2, x.sub_key
        from (select array_to_string((string_to_array(c.overture_hierarchy, ' > '))[1:2], ' > ') as path2,
                     case p.level when 3 then p.group_key else p.node_key end as sub_key
              from p join public.final_categories c on c.final_id = p.final_id
              where c.origin = 'overture_added' and p.level >= 2) x
        order by x.path2, x.sub_key
    ), cands as (                                  -- every known category name with its Sub and Main
        select fc.name, so.sub_key, so.main_key
        from public.final_categories fc join so on so.final_id = fc.final_id
        union
        select cm.source_display_name, ps.sub_key, 'o:' || split_part(cm.source_path, ' > ', 1)
        from public.category_map cm
        left join psub ps on ps.path2 = array_to_string((string_to_array(cm.source_path, ' > '))[1:2], ' > ')
        where cm.source = 'overture' and cm.source_display_name <> ''
          and exists (select 1 from p where p.node_key = 'o:' || split_part(cm.source_path, ' > ', 1))
    ), ev as (
        select so.sub_key, so.main_key, count(*) as n
        from public.businesses b
        join so on so.final_id = b.final_category_id
        where b.merged_into_id is null and b.google_category = p_cat
          and not exists (select 1 from public.field_sources fs
                          where fs.business_id = b.id and fs.field = 'final_category_id' and fs.is_current
                            and fs.value = b.final_category_id and fs.note like 'auto:%')
        group by 1, 2
    ), words as (
        select distinct x.w
        from regexp_split_to_table(lower(g), '[^a-z0-9]+') as x (w)
        where length(x.w) >= 4 and not (x.w = any (generic))
    ), wm as (
        select words.w, c.name, c.sub_key, c.main_key
        from words join cands c on c.name ~* ('\m' || left(words.w, 6))
    ), wn as (
        select wm.w, count(*) as n from wm group by 1
    ), sub_w as (
        select wm.sub_key as k, min(wm.main_key) as main_key, sum(1.0 / wn.n) as s
        from wm join wn on wn.w = wm.w where wm.sub_key is not null group by 1
    ), main_w as (
        select wm.main_key as k, sum(1.0 / wn.n) as s from wm join wn on wn.w = wm.w group by 1
    ), sub_e as (
        select ev.sub_key as k, sum(ev.n) as n, sum(sum(ev.n)) over () as tot from ev where ev.sub_key is not null group by 1
    ), main_e as (
        select ev.main_key as k, sum(ev.n) as n, sum(sum(ev.n)) over () as tot from ev group by 1
    ), top as (
        select 'sub_e' as src, k, n::numeric as s, tot::numeric as tot,
               row_number() over (order by n desc, k) as rn, count(*) over () as cnt,
               lead(n) over (order by n desc, k)::numeric as nxt from sub_e
        union all
        select 'sub_w', k, s, null, row_number() over (order by s desc, k), count(*) over (), lead(s) over (order by s desc, k) from sub_w
        union all
        select 'main_w', k, s, null, row_number() over (order by s desc, k), count(*) over (), lead(s) over (order by s desc, k) from main_w
        union all
        select 'main_e', k, n, tot, row_number() over (order by n desc, k), count(*) over (), lead(n) over (order by n desc, k) from main_e
    ), cand as (
        select 1 as step, t.k, 3 as lvl,
               'Overture gave ' || t.s || ' of ' || t.tot || ' of these businesses a category in this Sub' as why
        from top t where t.src = 'sub_e' and t.rn = 1 and t.s * 2 > t.tot
        union all
        select 2, t.k, 3, 'the words of the name fit this Sub (' || round(t.s, 2) || ')'
        from top t
        where t.src = 'sub_w' and t.rn = 1 and t.s >= 0.75 and t.s > coalesce(t.nxt, 0)
          and not exists (select 1 from top e join sub_w sw on sw.k = t.k     -- must agree with Overture's Main, if any
                          where e.src = 'main_e' and e.rn = 1 and e.s * 2 > e.tot and e.k <> sw.main_key)
        union all
        select 3, t.k, 2, 'Overture gave ' || t.s || ' of ' || t.tot || ' of these businesses a category in this Main'
        from top t where t.src = 'main_e' and t.rn = 1 and t.s * 2 > t.tot
        union all
        select 4, t.k, 2, 'the words of the name fit this Main (' || round(t.s, 2) || ')'
        from top t where t.src = 'main_w' and t.rn = 1 and t.s >= 0.5 and t.s > coalesce(t.nxt, 0)
        union all
        select 9, null, 1, 'no Sub or Main fits: a new Main'
    )
    select 'new'::text, null::text, c.k, c.lvl::smallint, c.why
    from cand c
    order by c.step
    limit 1;
end;
$$;

-- 4) do it: plan, make the categories, map them, defaults for own search words, then apply to the businesses
create or replace function public.auto_categorize()
returns jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
    rec record;
    pl record;
    v_id text;
    made jsonb;
    n_new integer := 0;
    n_skip integer := 0;
    n_def integer := 0;
    skipped text[] := '{}';
    created text[] := '{}';
begin
    if not public.collect_may_write() then
        raise exception 'auto_categorize: admins or the engine only';
    end if;
    perform pg_catalog.pg_advisory_xact_lock(4242003);                -- one run at a time

    for rec in
        select g.gc
        from (select distinct btrim(b.google_category) as gc
              from public.businesses b
              where b.merged_into_id is null and coalesce(btrim(b.google_category), '') <> '') g
        where not exists (select 1 from public.google_category_match(g.gc))
        order by 1
    loop
        select * into pl from public.google_category_plan(rec.gc);
        if pl.action is null or pl.action = 'skip' then
            n_skip := n_skip + 1;
            skipped := skipped || rec.gc;
            continue;
        end if;
        if pl.action = 'use' then
            v_id := pl.final_id;
        else
            begin
                made := public.add_category(coalesce(pl.parent_key, ''), rec.gc);
                v_id := made ->> 'final_id';
            exception when others then
                n_skip := n_skip + 1;
                skipped := skipped || (rec.gc || ': ' || sqlerrm);
                continue;
            end;
            update public.final_categories
            set decided_by = 'claude', flag_note = 'made automatically from a Google category'
            where final_id = v_id;
            n_new := n_new + 1;
            created := created || (rec.gc || ' -> ' || v_id);
        end if;
        insert into public.category_map (mapping_version, source, source_id, source_category, source_display_name,
                                         final_id, match_type, confidence, reason, decided_by)
        values ('auto', 'google', '', rec.gc, rec.gc, v_id, 'auto', 'low', coalesce(pl.reason, ''), 'claude')
        on conflict (mapping_version, source, source_category, source_id) do nothing;
    end loop;

    -- own search words: default = the first category of the keyword profile, when the found businesses agree
    with k as (
        select kw.id,
               (select p.fid
                from public.keyword_profiles kp
                cross join lateral unnest(kp.final_category_ids) with ordinality as p (fid, ord)
                join public.final_categories f on f.final_id = p.fid and f.is_active and f.duplicate_of is null
                where kp.keyword_id = kw.id
                order by p.ord
                limit 1) as prof,
               (select b.final_category_id
                from public.business_keywords bk
                join public.businesses b on b.id = bk.business_id and b.merged_into_id is null
                where bk.keyword_id = kw.id and bk.match_via = 'google_search' and b.final_category_id is not null
                group by 1
                order by count(*) desc, 1
                limit 1) as top
        from public.keywords kw
        where kw.kind = 'KEYWORD' and kw.final_category_id is null and kw.default_category_id is null
          and exists (select 1 from public.business_keywords bk where bk.keyword_id = kw.id and bk.match_via = 'google_search')
    )
    update public.keywords kk
    set default_category_id = k.prof
    from k
    where kk.id = k.id and k.prof is not null and k.prof = k.top;
    get diagnostics n_def = row_count;

    return jsonb_build_object('new_categories', n_new, 'created', to_jsonb(created),
                              'skipped', n_skip, 'skipped_texts', to_jsonb(skipped),
                              'keyword_defaults', n_def)
           || public.apply_google_categories();
end;
$$;

revoke all on function public.google_category_plan(text) from public, anon;
revoke all on function public.auto_categorize() from public, anon;
revoke all on function public.add_category(text, text) from public, anon;
grant execute on function public.google_category_plan(text) to authenticated, service_role;
grant execute on function public.auto_categorize() to authenticated, service_role;
grant execute on function public.add_category(text, text) to authenticated, service_role;

-- 5) run it now
select public.auto_categorize() as auto_result;

notify pgrst, 'reload schema';
