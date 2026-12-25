// Companies query: shared by the Companies page and its CSV export (same filters, same order).
import type { CompanyFilters } from "@/lib/companies";
import { likeText } from "@/lib/companies";
import { OK_STATUSES } from "@/lib/emailCheck";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Query = any; // a Supabase query builder

export type CompanyRow = {
  id: number; name: string; domain: string | null; website_url: string | null; phone: string | null;
  email: string | null; emails: string[] | null; suburb: string | null; state: string | null; country: string | null;
  source: string; rating: number | null; review_count: number | null; google_category: string | null;
  category_items: { id: string; name: string; group_id: string; category_groups: { name: string } | null } | null;
  people: { count: number }[];
  social_profiles: { platform: string; url: string }[];
  email_best?: { email: string; status: string; score: number; business_match?: string; match_score?: number } | null;   // email check (Email column)
};

/** select list: embedded tables with !inner() are only there to filter (keyword, has people, has social). */
export function selectFor(f: CompanyFilters) {
  let s = "id, name, domain, website_url, phone, email, emails, suburb, state, country, source, rating, review_count, " +
          "google_category, category_items(id, name, group_id, category_groups(name)), people(count), social_profiles(platform, url)";
  if (f.kw) s += ", bk:business_keywords!inner()";
  if (f.people) s += ", pf:people!inner()";
  if (f.social) s += ", sf:social_profiles!inner()";
  if (f.list) s += ", lc:list_companies!inner()";
  if (f.grp) s += ", ci:category_items!inner()";
  if (f.es === "unchecked") s += ", eb:email_best()";             // has an email the check has not seen yet
  else if (f.es || f.bm) s += ", eb:email_best!inner()";          // email check status / business match filter
  return s;
}

/** the same filter joins, but only the id (used to add "all matching companies" to a list) */
export function idSelectFor(f: CompanyFilters) {
  return "id" + selectFor(f).split("social_profiles(platform, url)")[1];
}

/** the "People" count only counts real people (not headings the crawler mistook for names, not duplicate copies).
 *  Use on queries whose select has people(count) (selectFor), not on idSelectFor. */
export function realPeopleCount(q: Query): Query {
  return q.eq("people.is_person", true).is("people.duplicate_of", null);
}

export function applyFilters(q: Query, f: CompanyFilters): Query {
  q = q.is("merged_into_id", null);
  if (f.people) q = q.eq("pf.is_person", true).is("pf.duplicate_of", null);
  if (f.q) { const t = likeText(f.q); q = q.or(`name.ilike.*${t}*,domain.ilike.*${t}*`); }
  if (f.list) q = q.eq("lc.list_id", Number(f.list));
  if (f.kw) q = q.eq("bk.keyword_id", Number(f.kw)).eq("bk.is_current", true);
  if (f.cat) q = q.eq("category_item_id", f.cat);              // YOUR category list (new)
  if (f.grp) q = q.eq("ci.group_id", f.grp);
  if (f.country) q = q.eq("country", f.country);
  if (f.state) q = q.eq("state", f.state);
  if (f.suburb) q = q.ilike("suburb", `${likeText(f.suburb)}%`);
  if (f.source) q = q.eq("source", f.source);
  if (f.email) q = q.neq("email", "");
  if (f.phone) q = q.neq("phone", "");
  if (f.website) q = q.neq("website_url", "");
  if (f.rating) q = q.gte("rating", f.rating);
  if (f.enrich) q = q.eq("enrich_status", f.enrich);
  if (f.es === "ok") q = q.in("eb.status", OK_STATUSES);        // verified or unverified: the domain takes mail
  else if (f.es === "unchecked") q = q.neq("email", "").is("eb", null);
  else if (f.es) q = q.eq("eb.status", f.es);                    // verified / unverified / risky / unknown / invalid / suppressed
  if (f.bm && f.es !== "unchecked") q = q.eq("eb.business_match", f.bm);   // high / medium / low
  if (f.bl) q = q.or("is_business_like.eq.true,source.in.(google,both)"); // Google listings are businesses
  return q;
}

export function order(q: Query, f: CompanyFilters): Query {
  if (f.sort === "rating") q = q.order("rating", { ascending: false, nullsFirst: false });
  if (f.sort === "reviews") q = q.order("review_count", { ascending: false, nullsFirst: false });
  if (f.sort === "recent") q = q.order("created_at", { ascending: false });
  return q.order("name").order("id");
}

