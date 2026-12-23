// Collect page (keyword x place). Types and small helpers shared by the server actions and the client.
// All numbers come from the database functions in engine/sql/collect_1/3/4.sql (collect_keyword_nodes,
// collect_keyword_search, collect_keyword_biz, collect_places, collect_place_biz, collect_footer); nothing is counted
// in the browser.
//
// Ticks are the filter: ticked keywords decide what the places list counts, ticked places decide what the keyword
// list counts. Nothing ticked in a list = all of it. In "Only what I pick" mode the same ticks are what gets collected.

export type KwLevel = "cat" | "sub" | "kw";
export type KwKind = "category" | "subcategory" | "keyword";

/** One row of collect_keyword_nodes / collect_keyword_search: a category, subcategory or keyword. */
export type KwNode = {
  node_key: string; label: string; node_kind: KwKind; source: string;
  priority: number | null; paused: boolean; leaves: number; active_leaves: number; places: number; pairs: number;
  done: number; covered: number; failed: number; blocked: number; todo: number;
  done_pct: number | null; covered_pct: number | null; has_children: boolean;
  path?: string | null; // search results only: "Category › Subcategory"
  overture_biz?: number; google_biz?: number; // businesses found (collect_keyword_biz), in the ticked places
};

/** One row of collect_places (country, state or location), plus Overture rows from collect_overture. */
export type PlaceNode = {
  node_key: string; label: string; level: "country" | "state" | "location"; locations: number; keywords: number;
  pairs: number; done: number; covered: number; failed: number; blocked: number; todo: number;
  overture_done: number; overture_status: string | null; has_children: boolean;
  overture_biz?: number; google_biz?: number; // businesses found (collect_place_biz), for the ticked keywords
};

export type KwScope = { cats: string[]; subs: string[]; ids: number[] };
export type PlaceScope = { states: string[]; locIds: number[] }; // states: "AU" or "AU|NSW"
export type Selection = { mode: "priority" | "picked" } & KwScope & PlaceScope;

export type KwTree = { roots: KwNode[]; kids: Record<string, KwNode[]> };
export type PlaceTree = { roots: PlaceNode[]; kids: Record<string, PlaceNode[]> };
export type OpenKw = { key: string; kind: KwKind };
export type OpenPlace = { key: string; count: number }; // count = rows already shown (paged lists)

export type Footer = {
  keywords: number; places: number; searches_to_do: number; collectors_collecting: number;
  engine_online: boolean; engine_state: string | null; counts_updated_at: string | null;
};

export type PlaceCount = {
  country: string; state: string; locations: number; overture_done: number; overture_active: number; overture_rows: number;
};

export type Collector = {
  id: number; name: string; state: string | null; status_text: string | null; last_seen_at: string | null;
  paused: boolean | null; revoked_at: string | null; app_version: string | null;
};

export const LOC_PAGE = 200;

export const COUNTRY: Record<string, string> = { AU: "Australia", NZ: "New Zealand" };
export const AU_STATE: Record<string, string> = {
  ACT: "Australian Capital Territory", NSW: "New South Wales", NT: "Northern Territory", QLD: "Queensland",
  SA: "South Australia", TAS: "Tasmania", VIC: "Victoria", WA: "Western Australia",
};
/** "AU" -> Australia, "AU|NSW" -> New South Wales, NZ regions stay as they are */
export function areaName(country: string, state?: string | null): string {
  if (!state) return COUNTRY[country] ?? country;
  return country === "AU" ? AU_STATE[state] ?? state : state;
}

export function kwIdOf(key: string): number | null {
  const m = /^kw:(\d+)$/.exec(key);
  return m ? Number(m[1]) : null;
}
export const locIdOf = (key: string) => Number(key.replace(/^loc:/, ""));

export const noTicks = (s: KwScope & PlaceScope) => ({
  kw: s.cats.length + s.subs.length + s.ids.length === 0,
  place: s.states.length + s.locIds.length === 0,
});

export const fmt = (n: number | null | undefined) => (n ?? 0).toLocaleString("en-US");

/** "0%", "<0.1%", "6.1%" */
export function pct(part: number, whole: number): string {
  if (!whole || !part) return "0%";
  const p = (100 * part) / whole;
  return p < 0.1 ? "<0.1%" : p >= 99.95 && part < whole ? "99.9%" : `${p.toFixed(p >= 10 ? 0 : 1)}%`;
}

/** bar width in %, at least 2% when there is anything, so a tiny share stays visible */
export function barW(part: number, whole: number): string {
  if (!whole || !part) return "0%";
  return `${Math.min(100, Math.max(2, (100 * part) / whole))}%`;
}

export const PRIORITY: Record<number, string> = { 1: "Low", 2: "Normal", 3: "High" };
/** the Priority dropdown: High runs first, Paused is not collected at all */
export type PriorityChoice = "high" | "normal" | "low" | "paused";
export function priorityChoice(n: Pick<KwNode, "priority" | "paused">): PriorityChoice | "mixed" {
  if (n.paused) return "paused";
  return n.priority === 3 ? "high" : n.priority === 2 ? "normal" : n.priority === 1 ? "low" : "mixed";
}
