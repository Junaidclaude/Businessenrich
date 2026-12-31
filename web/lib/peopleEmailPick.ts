// People finder > Find email: which people. The list shows people (or their companies) with filters: whether they
// have an email (or nobody at their company has one), level, company name, country, Business Category, a people
// search, and people searched in the last 30 days left out. Used by FindEmailTab (the list) and findPeopleEmails.
import { likeText } from "@/lib/companies";
import { EMAIL_MAX_CHOICES, LEVELS, RECENT_DAYS } from "@/lib/peopleEmail";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Query = any; // a Supabase query builder
type SP = Record<string, string | string[] | undefined>;

export type EmailPick = {
  view: "people" | "companies";
  em: "none" | "co" | "has" | "any";   // no email yet / nobody at the company has one / has one / any
  q: string;                            // company name contains
  cty: string[];
  grp: string[];
  level: string;                        // LEVELS key
  pj: number;                           // people found by this people search
  recent: boolean;                      // leave out people searched in the last 30 days
  page: number;
};

export const EMAIL_PICK_SIZE = 50;
/** ticked people (or the people of ticked companies) per search: the most the button takes in one go */
export const EMAIL_TICK_MAX = Math.max(...EMAIL_MAX_CHOICES);
export const EMAIL_FILTERS: { key: EmailPick["em"]; label: string }[] = [
  { key: "none", label: "No email yet" },
  { key: "co", label: "Nobody at the company has an email" },
  { key: "has", label: "Has an email" },
  { key: "any", label: "Any" },
];

const many = (v: string | string[] | undefined) => (Array.isArray(v) ? v : v ? [v] : []).flatMap((s) => s.split(",")).map((s) => s.trim()).filter(Boolean);
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();

export function parseEmailPick(sp: SP): EmailPick {
  const set = one(sp.f) === "1";            // the form was sent (an unticked box is not sent)
  const em = one(sp.em);
  return {
    view: one(sp.view) === "companies" ? "companies" : "people",
    em: em === "co" || em === "has" || em === "any" ? em : "none",
    q: one(sp.q).replace(/\s+/g, " ").slice(0, 80),
    cty: [...new Set(many(sp.cty).filter((c) => /^[A-Z]{2}$/i.test(c)).map((c) => c.toUpperCase()))].slice(0, 20),
    grp: [...new Set(many(sp.grp).filter((g) => /^C\d{2,3}$/i.test(g)).map((g) => g.toUpperCase()))].slice(0, 200),
    level: LEVELS.some((l) => l.key === one(sp.level)) ? one(sp.level) : "",
    pj: /^\d{1,12}$/.test(one(sp.pj)) ? Number(one(sp.pj)) : 0,
    recent: set ? one(sp.recent) === "1" : true,
    page: Math.max(1, Math.min(10000, Number.parseInt(one(sp.page) || "1", 10) || 1)),
  };
}

/** the filters as a query string (also sent with the buttons, so the server takes the same people) */
export function emailPickQuery(f: EmailPick): string {
  const p = new URLSearchParams({ tab: "email", f: "1", view: f.view, em: f.em });
  if (f.q) p.set("q", f.q);
  for (const c of f.cty) p.append("cty", c);
  for (const g of f.grp) p.append("grp", g);
  if (f.level) p.set("level", f.level);
  if (f.pj) p.set("pj", String(f.pj));
  if (f.recent) p.set("recent", "1");
  if (f.page > 1) p.set("page", String(f.page));
  return p.toString();
}

export function emailPickHref(f: EmailPick, change: Partial<EmailPick> = {}): string {
  return `/admin/people-finder?${emailPickQuery({ ...f, page: 1, ...change })}`;
}

const since = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();
/** a settled answer is kept 30 days; "no clear answer" (often greylisting) may be asked again the next day */
const recentOr = () =>
  `email_checked_at.is.null,email_checked_at.lt.${since(RECENT_DAYS)},and(email_status.eq.no_answer,email_checked_at.lt.${since(1)})`;

// ---- people (view people, and what the buttons take) ----

/** select list of people; withRows = what the list shows */
export function peopleSelect(f: EmailPick, withRows: boolean): string {
  const inB = [
    withRows ? "name, website_url, suburb, state, country" : "website_url",
    f.grp.length && "ci:category_items!inner()",
    f.em === "co" && "ep:people()",
  ].filter(Boolean).join(", ");
  return withRows
    ? `id, name, title, seniority, email, email_status, email_score, email_checked_at, business_id, b:businesses!inner(${inB})`
    : `id, name, first_name, last_name, seniority, b:businesses!inner(${inB})`;
}

/** real people with a first name at a company with a website, and the filters */
export function applyPeople(q: Query, f: EmailPick): Query {
  q = q.eq("is_person", true).is("duplicate_of", null).neq("first_name", "")
    .neq("b.website_url", "").is("b.merged_into_id", null);
  if (f.em === "none" || f.em === "co") q = q.is("email", null);
  if (f.em === "has") q = q.not("email", "is", null);
  // nobody at the company has an email
  if (f.em === "co") q = q.eq("b.ep.is_person", true).is("b.ep.duplicate_of", null).not("b.ep.email", "is", null).is("b.ep", null);
  const level = LEVELS.find((l) => l.key === f.level);
  if (level?.take.length) q = q.in("seniority", level.take);
  if (f.pj) q = q.eq("source_job_id", f.pj);
  if (f.recent) q = q.or(recentOr());
  if (f.q) q = q.ilike("b.name", `%${likeText(f.q)}%`);
  if (f.cty.length) q = q.in("b.country", f.cty.includes("UK") ? [...f.cty, "GB"] : f.cty);
  if (f.grp.length) q = q.in("b.ci.group_id", f.grp);
  return q;
}

// ---- companies (view companies) ----

/** companies with at least one person the filters take (mf); m = how many it takes, ap = its people, wp = with an
 *  email. (A count is always there, even 0, so the count itself cannot leave companies out: mf does.) */
export function companiesSelect(f: EmailPick): string {
  return [
    "id, name, website_url, suburb, state, country, mf:people!inner(), m:people(count), ap:people(count), wp:people(count)",
    f.grp.length && "ci:category_items!inner()",
    f.em === "co" && "ep:people()",
  ].filter(Boolean).join(", ");
}

export function applyCompanies(q: Query, f: EmailPick): Query {
  q = q.is("merged_into_id", null).neq("website_url", "")
    .eq("ap.is_person", true).is("ap.duplicate_of", null)
    .eq("wp.is_person", true).is("wp.duplicate_of", null).not("wp.email", "is", null)
  // the same filters on mf (which companies) and m (how many of their people)
  const level = LEVELS.find((l) => l.key === f.level);
  for (const t of ["mf", "m"]) {
    q = q.eq(`${t}.is_person`, true).is(`${t}.duplicate_of`, null).neq(`${t}.first_name`, "");
    if (f.em === "none" || f.em === "co") q = q.is(`${t}.email`, null);
    if (f.em === "has") q = q.not(`${t}.email`, "is", null);
    if (level?.take.length) q = q.in(`${t}.seniority`, level.take);
    if (f.pj) q = q.eq(`${t}.source_job_id`, f.pj);
    if (f.recent) q = q.or(recentOr(), { referencedTable: t });
  }
  if (f.em === "co") q = q.eq("ep.is_person", true).is("ep.duplicate_of", null).not("ep.email", "is", null).is("ep", null);
  if (f.q) q = q.ilike("name", `%${likeText(f.q)}%`);
  if (f.cty.length) q = q.in("country", f.cty.includes("UK") ? [...f.cty, "GB"] : f.cty);
  if (f.grp.length) q = q.in("ci.group_id", f.grp);
  return q;
}
