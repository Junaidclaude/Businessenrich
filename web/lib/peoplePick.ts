// People finder > Find people: which companies. Filters with several choices each (Business Category, country,
// state), whether the company has people yet, and the matching companies page by page (each with its people count)
// so they can be ticked one by one or all taken at once. Used by FindPeopleTab (the list) and startPeopleFind (all).
import { likeText } from "@/lib/companies";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Query = any; // a Supabase query builder
type SP = Record<string, string | string[] | undefined>;

export type PickFilters = {
  grp: string[];            // Business Category groups (C01 …)
  cty: string[];            // countries (AU, NZ, UK …)
  st: string[];             // states / regions
  q: string;                // name or domain contains
  list: string;             // one of my lists
  pp: "none" | "has" | "any";   // people found yet
  web: boolean;             // has a website
  li: boolean;              // its LinkedIn company page is known
  page: number;
};

export const PICK_SIZE = 50;

const many = (v: string | string[] | undefined) => (Array.isArray(v) ? v : v ? [v] : []).flatMap((s) => s.split(",")).map((s) => s.trim()).filter(Boolean);
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();

export function parsePick(sp: SP): PickFilters {
  const pp = one(sp.pp);
  const set = one(sp.f) === "1";            // the form was sent (unticked boxes are not sent)
  return {
    grp: [...new Set(many(sp.grp).filter((g) => /^C\d{2,3}$/i.test(g)).map((g) => g.toUpperCase()))].slice(0, 200),
    cty: [...new Set(many(sp.cty).filter((c) => /^[A-Z]{2}$/i.test(c)).map((c) => c.toUpperCase()))].slice(0, 20),
    st: [...new Set(many(sp.st).map((s) => s.slice(0, 60)))].slice(0, 50),
    q: one(sp.q).replace(/\s+/g, " ").slice(0, 80),
    list: /^\d{1,12}$/.test(one(sp.list)) ? one(sp.list) : "",
    pp: pp === "has" || pp === "any" ? pp : "none",
    web: set ? one(sp.web) === "1" : true,
    li: one(sp.li) === "1",
    page: Math.max(1, Math.min(10000, Number.parseInt(one(sp.page) || "1", 10) || 1)),
  };
}

/** the URL of the Find people tab with these filters (page 1 unless given) */
export function pickHref(f: PickFilters, change: Partial<PickFilters> = {}, extra: Record<string, string> = {}): string {
  return `/admin/people-finder?${pickQuery({ ...f, page: 1, ...change })}${Object.entries(extra).map(([k, v]) => `&${k}=${encodeURIComponent(v)}`).join("")}`;
}

/** the filters as a query string (also sent with "Start for all" so the server takes the same companies) */
export function pickQuery(f: PickFilters): string {
  const p = new URLSearchParams({ tab: "find", f: "1" });
  for (const g of f.grp) p.append("grp", g);
  for (const c of f.cty) p.append("cty", c);
  for (const s of f.st) p.append("st", s);
  if (f.q) p.set("q", f.q);
  if (f.list) p.set("list", f.list);
  p.set("pp", f.pp);
  if (f.web) p.set("web", "1");
  if (f.li) p.set("li", "1");
  if (f.page > 1) p.set("page", String(f.page));
  return p.toString();
}

/** select list; withRows = the columns the list shows (else only the id, for "Start for all") */
export function pickSelect(f: PickFilters, withRows: boolean): string {
  let s = withRows
    ? "id, name, website_url, suburb, state, country, company_size, linkedin_members, category_items(name), people(count), lp:social_profiles(url, platform, kind)"
    : "id";
  if (f.grp.length) s += ", ci:category_items!inner()";
  if (f.list) s += ", lc:list_companies!inner()";
  if (f.pp === "none") s += ", np:people()";
  if (f.pp === "has") s += ", hp:people!inner()";
  if (f.li) s += ", sp:social_profiles!inner()";
  return s;
}

export function applyPick(q: Query, f: PickFilters, withRows: boolean): Query {
  q = q.is("merged_into_id", null);
  if (withRows) q = q.eq("people.is_person", true).is("people.duplicate_of", null).eq("lp.platform", "linkedin").eq("lp.kind", "company");
  if (f.grp.length) q = q.in("ci.group_id", f.grp);
  if (f.list) q = q.eq("lc.list_id", Number(f.list));
  // no real person yet (rows the crawler mistook for names, and duplicates, do not count)
  if (f.pp === "none") q = q.eq("np.is_person", true).is("np.duplicate_of", null).is("np", null);
  if (f.pp === "has") q = q.eq("hp.is_person", true).is("hp.duplicate_of", null);
  if (f.li) q = q.eq("sp.platform", "linkedin").eq("sp.kind", "company");
  if (f.cty.length) q = q.in("country", f.cty.includes("UK") ? [...f.cty, "GB"] : f.cty);
  if (f.st.length) q = q.in("state", f.st);
  if (f.q) { const t = likeText(f.q); q = q.or(`name.ilike.*${t}*,domain.ilike.*${t}*`); }
  if (f.web) q = q.neq("website_url", "");
  return q;
}
