// Companies page filters. They live in the URL (?kw=2&state=ACT&email=1...), so every view can be bookmarked and the
// server does the filtering and paging. Values from the browser are cleaned here and never trusted.
import { EMAIL_FILTERS, MATCH_FILTERS } from "@/lib/emailCheck";

export const PAGE_SIZES = [10, 25, 50, 100] as const;   // rows per page (default 10)
export const SOURCES = ["google", "overture", "both"] as const;
export const ENRICH = ["ok", "google_only", "overture_only", "no_website", "unreachable", "blocked_robots"] as const;
export const SORTS = { name: "Name A–Z", rating: "Rating", reviews: "Most reviews", recent: "Recently added" } as const;

export type CompanyFilters = {
  q: string;          // name or domain
  kw: string;         // keyword id
  grp: string;        // business category in YOUR list (C01 ...)
  cat: string;        // subcategory in YOUR list (G0001 Google / O0001 from Overture) = businesses.category_item_id
  country: string;
  state: string;
  suburb: string;
  source: string;
  email: boolean; phone: boolean; website: boolean; people: boolean; social: boolean;
  rating: number;     // minimum rating, 0 = any
  enrich: string;
  es: string;         // email check status: verified / ok / unverified / risky / ... (EMAIL_FILTERS in lib/emailCheck.ts)
  bm: string;         // business match of the best email: high / medium / low (MATCH_FILTERS)
  bl: boolean;        // business-like only (default on)
  sort: keyof typeof SORTS;
  page: number;
  size: number;       // rows per page: 10 / 25 / 50 / 100
  cols: string;       // chosen table columns (comma list), "" = default
  list: string;       // saved list id: only companies in this list
};

type SP = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();
const clean = (s: string, max: number) => s.replace(/[^\p{L}\p{N} .,'&()\-]/gu, " ").replace(/\s+/g, " ").trim().slice(0, max);

export function parseCompanyFilters(sp: SP): CompanyFilters {
  const submitted = one(sp.f) === "1";
  const source = one(sp.source).toLowerCase();
  const enrich = one(sp.enrich);
  const sort = one(sp.sort) as keyof typeof SORTS;
  const rating = Number(one(sp.rating));
  return {
    q: clean(one(sp.q), 100),
    kw: /^\d{1,12}$/.test(one(sp.kw)) ? one(sp.kw) : "",
    grp: /^C\d{2,3}$/i.test(one(sp.grp)) ? one(sp.grp).toUpperCase() : "",
    cat: /^[GO]\d{4}$/i.test(one(sp.cat)) ? one(sp.cat).toUpperCase() : "",
    country: /^[A-Z]{2}$/i.test(one(sp.country)) ? one(sp.country).toUpperCase() : "",
    state: clean(one(sp.state), 60),
    suburb: clean(one(sp.suburb), 60),
    source: (SOURCES as readonly string[]).includes(source) ? source : "",
    email: one(sp.email) === "1", phone: one(sp.phone) === "1", website: one(sp.website) === "1",
    people: one(sp.people) === "1", social: one(sp.social) === "1",
    rating: [3, 3.5, 4, 4.5].includes(rating) ? rating : 0,
    enrich: (ENRICH as readonly string[]).includes(enrich) ? enrich : "",
    es: Object.hasOwn(EMAIL_FILTERS, one(sp.es)) ? one(sp.es) : "",
    bm: Object.hasOwn(MATCH_FILTERS, one(sp.bm)) ? one(sp.bm) : "",
    bl: submitted ? one(sp.bl) === "1" : one(sp.bl) !== "0",
    sort: sort in SORTS ? sort : "name",
    page: Math.max(1, Math.min(100000, Number.parseInt(one(sp.page) || "1", 10) || 1)),
    size: (PAGE_SIZES as readonly number[]).includes(Number(one(sp.size))) ? Number(one(sp.size)) : 10,
    cols: one(sp.cols).replace(/[^a-z0-9_,]/g, "").slice(0, 400),
    list: /^\d{1,12}$/.test(one(sp.list)) ? one(sp.list) : "",
  };
}

export function companiesHref(f: CompanyFilters, change: Partial<CompanyFilters> = {}): string {
  const g = { ...f, ...change };
  const p = new URLSearchParams({ f: "1" });
  for (const k of ["q", "kw", "grp", "cat", "country", "state", "suburb", "source", "enrich", "es", "bm"] as const) if (g[k]) p.set(k, g[k]);
  for (const k of ["email", "phone", "website", "people", "social"] as const) if (g[k]) p.set(k, "1");
  if (g.rating) p.set("rating", String(g.rating));
  p.set("bl", g.bl ? "1" : "0");
  if (g.sort !== "name") p.set("sort", g.sort);
  if (g.page > 1) p.set("page", String(g.page));
  if (g.size !== 10) p.set("size", String(g.size));
  if (g.cols) p.set("cols", g.cols);
  if (g.list) p.set("list", g.list);
  return "/companies?" + p.toString();
}

/** Escape % and _ so a search is taken literally inside ILIKE; commas / brackets would break an or() filter. */
export function likeText(s: string): string {
  return s.replace(/[\\%_]/g, (c) => "\\" + c).replace(/[,()]/g, " ");
}

/** Only http(s) links are shown as links (data comes from outside sources). */
export function safeUrl(u: string | null | undefined): string | null {
  const s = (u ?? "").trim();
  return /^https?:\/\//i.test(s) ? s : null;
}

export const SOURCE_STYLE: Record<string, string> = {
  google: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  overture: "bg-sky-50 text-sky-700 ring-sky-200",
  both: "bg-orange-50 text-orange-700 ring-orange-200",  // same hue as the dashboard (google aqua, both orange, overture blue)
};

/** Stable soft colour for the letter avatar. */
export function avatarColor(name: string): string {
  const colors = ["bg-indigo-100 text-indigo-700", "bg-emerald-100 text-emerald-700", "bg-amber-100 text-amber-800",
    "bg-rose-100 text-rose-700", "bg-sky-100 text-sky-700", "bg-violet-100 text-violet-700", "bg-teal-100 text-teal-700"];
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return colors[h % colors.length];
}
