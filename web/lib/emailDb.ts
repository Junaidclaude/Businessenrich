// Admin > Email check > Database emails: which companies (with an email) to show / count / validate.
// Same filter names as the Companies page (kw, grp, cat, country, state, q, es, bm), so lib/companiesQuery.applyFilters
// does the filtering and both pages always agree.
import { parseCompanyFilters, type CompanyFilters } from "@/lib/companies";

type SP = Record<string, string | string[] | undefined>;

/** the Database tab's filters: always "has an email", never the business-like-only switch */
export function dbFilters(sp: SP): CompanyFilters {
  const f = parseCompanyFilters({ ...sp, f: "1" });
  return { ...f, email: true, bl: false, phone: false, website: false, people: false, social: false, list: "",
           source: "", rating: 0, enrich: "", suburb: "", size: 25 };
}

/** select list: the email check result as `eb` (inner join when filtering by status / business match, so applyFilters can use it) */
export function dbSelect(f: CompanyFilters, idOnly = false): string {
  const ebCols = idOnly ? "" : "email, status, score, checked_at, emails, business_match, match_score";
  let s = idOnly ? "id" : "id, name, domain, email, emails";
  if (f.es === "unchecked") s += `, eb:email_best(${ebCols})`;
  else if (f.es || f.bm) s += `, eb:email_best!inner(${ebCols})`;
  else if (!idOnly) s += `, eb:email_best(${ebCols})`;
  if (f.kw) s += ", bk:business_keywords!inner()";
  if (f.grp) s += ", ci:category_items!inner()";
  return s;
}

export function dbHref(f: CompanyFilters, change: Partial<CompanyFilters> & { page?: number } = {}): string {
  const g = { ...f, ...change };
  const p = new URLSearchParams({ tab: "database" });
  for (const k of ["q", "kw", "grp", "cat", "country", "state", "es", "bm"] as const) if (g[k]) p.set(k, String(g[k]));
  if (g.page > 1) p.set("page", String(g.page));
  return "/admin/emails?" + p.toString();
}
