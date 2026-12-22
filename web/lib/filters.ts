// Filters live in the URL (?q=...&state=...&page=2), so every view can be bookmarked and the server does the paging.

export const PAGE_SIZE = 50;
export const STATES = ["ACT", "NSW", "VIC", "QLD", "SA", "WA", "TAS", "NT"] as const;
export const SOURCES = ["google", "overture", "both"] as const;

export type Filters = {
  q: string;
  state: string;
  source: string;
  cat: string; // final_id (G0001 / O0536) or a category name typed by hand
  businessLike: boolean; // default ON
  hasEmail: boolean;
  hasPhone: boolean;
  hasWebsite: boolean;
  page: number;
  id: number | null; // business shown in the side panel
};

type SP = Record<string, string | string[] | undefined>;

function one(v: string | string[] | undefined): string {
  return (Array.isArray(v) ? v[0] : v ?? "").trim();
}

export function parseFilters(sp: SP): Filters {
  const submitted = one(sp.f) === "1"; // the filter form was used: an unticked box then means "off"
  const page = Math.max(1, Number.parseInt(one(sp.page) || "1", 10) || 1);
  const id = Number.parseInt(one(sp.id), 10);
  const state = one(sp.state).toUpperCase();
  const source = one(sp.source).toLowerCase();
  return {
    q: one(sp.q).slice(0, 100),
    state: (STATES as readonly string[]).includes(state) ? state : "",
    source: (SOURCES as readonly string[]).includes(source) ? source : "",
    cat: one(sp.cat).slice(0, 120),
    businessLike: submitted ? one(sp.bl) === "1" : one(sp.bl) !== "0",
    hasEmail: one(sp.email) === "1",
    hasPhone: one(sp.phone) === "1",
    hasWebsite: one(sp.website) === "1",
    page,
    id: Number.isFinite(id) && id > 0 ? id : null,
  };
}

/** URL for these filters with some values changed (e.g. another page, or a business opened in the panel). */
export function hrefFor(f: Filters, change: Partial<Filters> = {}): string {
  const g = { ...f, ...change };
  const p = new URLSearchParams();
  p.set("f", "1");
  if (g.q) p.set("q", g.q);
  if (g.state) p.set("state", g.state);
  if (g.source) p.set("source", g.source);
  if (g.cat) p.set("cat", g.cat);
  p.set("bl", g.businessLike ? "1" : "0");
  if (g.hasEmail) p.set("email", "1");
  if (g.hasPhone) p.set("phone", "1");
  if (g.hasWebsite) p.set("website", "1");
  if (g.page > 1) p.set("page", String(g.page));
  if (g.id) p.set("id", String(g.id));
  return "/?" + p.toString();
}

/** Escape % and _ so a name search is taken literally inside ILIKE. */
export function likeText(s: string): string {
  return s.replace(/[\\%_]/g, (c) => "\\" + c);
}

/** Only http(s) links are shown as links (data comes from outside sources). */
export function safeUrl(u: string | null | undefined): string | null {
  const s = (u ?? "").trim();
  return /^https?:\/\//i.test(s) ? s : null;
}
