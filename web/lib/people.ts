// People page filters + query (shared by the page and its CSV export). Filters live in the URL.
import { likeText } from "@/lib/companies";

export const PEOPLE_PAGE = 50;
/** quick role chips: each one is a word searched in role / role text */
export const ROLE_CHIPS = ["owner", "director", "founder", "manager", "principal", "psychologist", "counsellor", "practice manager"] as const;

/** seniority levels (people_names.py), most senior first, with the label shown in the app */
export const SENIORITY = {
  founder: "Founder", owner: "Owner", c_suite: "C-suite", partner: "Partner", director: "Director", head: "Head",
  manager: "Manager", senior: "Senior", entry: "Entry", staff: "Staff", unknown: "Unknown",
} as const;
export type Seniority = keyof typeof SENIORITY;
export const SENIORITY_STYLE: Record<string, string> = {
  founder: "bg-violet-50 text-violet-700 ring-violet-200", owner: "bg-violet-50 text-violet-700 ring-violet-200",
  c_suite: "bg-indigo-50 text-indigo-700 ring-indigo-200", partner: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  director: "bg-sky-50 text-sky-700 ring-sky-200", head: "bg-sky-50 text-sky-700 ring-sky-200",
  manager: "bg-teal-50 text-teal-700 ring-teal-200", senior: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  entry: "bg-slate-50 text-slate-600 ring-slate-200", staff: "bg-slate-50 text-slate-600 ring-slate-200",
  unknown: "bg-white text-slate-400 ring-slate-200",
};

export type PeopleFilters = {
  q: string; role: string; kw: string; country: string; state: string;
  email: boolean; linkedin: boolean; page: number;
  list: string;   // saved list id: only people in this list
  sen: string[];  // seniority levels (empty = any)
  all: boolean;   // also show entries marked "not a person" and duplicate copies of the same person
};

type SP = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();
const clean = (s: string, max: number) => s.replace(/[^\p{L}\p{N} .'&\-]/gu, " ").replace(/\s+/g, " ").trim().slice(0, max);

export function parsePeopleFilters(sp: SP): PeopleFilters {
  return {
    q: clean(one(sp.q), 80),
    role: clean(one(sp.role), 60).toLowerCase(),
    kw: /^\d{1,12}$/.test(one(sp.kw)) ? one(sp.kw) : "",
    country: /^[A-Z]{2}$/i.test(one(sp.country)) ? one(sp.country).toUpperCase() : "",
    state: clean(one(sp.state), 60),
    email: one(sp.email) === "1",
    linkedin: one(sp.linkedin) === "1",
    page: Math.max(1, Math.min(100000, Number.parseInt(one(sp.page) || "1", 10) || 1)),
    list: /^\d{1,12}$/.test(one(sp.list)) ? one(sp.list) : "",
    sen: [...new Set((Array.isArray(sp.sen) ? sp.sen : [sp.sen ?? ""]).join(",").split(","))]
      .map((x) => x.trim()).filter((x): x is Seniority => x in SENIORITY),
    all: one(sp.all) === "1",
  };
}

export function peopleHref(f: PeopleFilters, change: Partial<PeopleFilters> = {}, base = "/people"): string {
  const g = { ...f, ...change };
  const p = new URLSearchParams();
  for (const k of ["q", "role", "kw", "country", "state"] as const) if (g[k]) p.set(k, g[k]);
  if (g.email) p.set("email", "1");
  if (g.linkedin) p.set("linkedin", "1");
  if (g.page > 1) p.set("page", String(g.page));
  if (g.list) p.set("list", g.list);
  if (g.sen.length) p.set("sen", g.sen.join(","));
  if (g.all) p.set("all", "1");
  const s = p.toString();
  return s ? `${base}?${s}` : base;
}

export type PersonRow = {
  id: number; name: string; role: string | null; role_text: string | null; email: string | null; email_label: string | null;
  evidence_url: string | null; source: string | null; confidence: string | number | null; linkedin_url: string | null;
  found_at: string | null; last_seen_at: string | null;
  prefix: string; first_name: string; last_name: string; title: string; seniority: string;
  is_person: boolean; not_person_reason: string; duplicate_of: number | null;
  businesses: { id: number; name: string; domain: string | null; website_url: string | null; phone: string | null;
                email: string | null; google_category: string | null; postcode: string | null;
                suburb: string | null; state: string | null; country: string | null } | null;
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Query = any;

export function peopleSelect(f: PeopleFilters) {
  // the company is always joined (inner): a person always belongs to a company; the keyword filter goes through it
  let s = "id, name, role, role_text, email, email_label, evidence_url, source, confidence, linkedin_url, found_at, last_seen_at, " +
          "prefix, first_name, last_name, title, seniority, is_person, not_person_reason, duplicate_of, " +
          "businesses!inner(id, name, domain, website_url, phone, email, google_category, postcode, suburb, state, country, merged_into_id" +
          (f.kw ? ", bk:business_keywords!inner()" : "") + ")" +
          (f.list ? ", lp:list_people!inner()" : "");
  return s;
}

export function peopleFilters(q: Query, f: PeopleFilters): Query {
  q = q.is("businesses.merged_into_id", null);
  if (!f.all) q = q.eq("is_person", true).is("duplicate_of", null);
  if (f.sen.length) q = q.in("seniority", f.sen);
  if (f.q) { const t = likeText(f.q); q = q.or(`name.ilike.*${t}*,title.ilike.*${t}*,role.ilike.*${t}*,role_text.ilike.*${t}*`); }
  if (f.role) { const t = likeText(f.role); q = q.or(`title.ilike.*${t}*,role.ilike.*${t}*,role_text.ilike.*${t}*`); }
  if (f.list) q = q.eq("lp.list_id", Number(f.list));
  if (f.kw) q = q.eq("businesses.bk.keyword_id", Number(f.kw)).eq("businesses.bk.is_current", true);
  if (f.country) q = q.eq("businesses.country", f.country);
  if (f.state) q = q.eq("businesses.state", f.state);
  if (f.email) q = q.neq("email", "");
  if (f.linkedin) q = q.neq("linkedin_url", "");
  return q.order("name").order("id");
}
