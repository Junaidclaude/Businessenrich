"use server";

// Collect page actions. They run as the LOGGED-IN USER (publishable key + login cookie): Row Level Security and the
// admin checks inside the database functions decide what is allowed. Every action also checks admin itself (a server
// action can be called directly); the check runs NEXT TO the queries, so it adds no waiting time. No secret key here.
import type { SupabaseClient } from "@supabase/supabase-js";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin, likeText } from "@/lib/admin";
import {
  LOC_PAGE, type Footer, type KwNode, type KwScope, type KwTree, type OpenKw, type OpenPlace, type PlaceNode,
  type PlaceScope, type PlaceTree, type PriorityChoice, type Selection,
} from "@/lib/collect";

type Biz = { node_key: string; overture_biz: number; google_biz: number };
/** adds the "businesses found" numbers to rows with the same node_key */
function withBiz<T extends { node_key: string }>(rows: T[], biz: Biz[]): (T & { overture_biz: number; google_biz: number })[] {
  const m = new Map(biz.map((b) => [b.node_key, b]));
  return rows.map((r) => ({ ...r, overture_biz: Number(m.get(r.node_key)?.overture_biz ?? 0), google_biz: Number(m.get(r.node_key)?.google_biz ?? 0) }));
}

type Res<T> = { data?: T; error?: string };

/** Runs `work` and the admin check at the same time; the result is only returned to an admin. */
async function asAdmin<T>(work: (s: SupabaseClient) => Promise<T>): Promise<Res<T>> {
  try {
    const { env, problem } = readPublicEnv();
    if (!env) throw new Error(problem ?? "configuration problem");
    const supabase = await createClient(env);
    const [claims, admin, data] = await Promise.all([supabase.auth.getClaims(), isAdmin(supabase), work(supabase)]);
    if (!claims.data?.claims) throw new Error("not logged in");
    if (!admin) throw new Error("no access: you are not in the admins table");
    return { data };
  } catch (e) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
}

// ------------------------------------------------------------------------------------------------ input cleaning
const keyList = (xs: unknown, max = 500) =>
  (Array.isArray(xs) ? xs : []).map((x) => String(x).slice(0, 300)).filter(Boolean).slice(0, max);
const idList = (xs: unknown, max = 2000) =>
  (Array.isArray(xs) ? xs : []).map((x) => Number(x)).filter((x) => Number.isInteger(x) && x > 0).slice(0, max);
const orNull = <T,>(xs: T[]) => (xs.length ? xs : null);
const kwParams = (s?: KwScope | null) =>
  ({ p_cats: orNull(keyList(s?.cats)), p_subs: orNull(keyList(s?.subs)), p_ids: orNull(idList(s?.ids)) });
const placeParams = (s?: PlaceScope | null) => ({ p_states: orNull(keyList(s?.states)), p_loc_ids: orNull(idList(s?.locIds)) });
// letters, digits, space, ' and - only; then % and _ escaped, so the search is literal inside ILIKE
const cleanSearch = (q: unknown) => likeText(String(q ?? "").replace(/[^\p{L}\p{N} '\-]/gu, "").trim().slice(0, 60));
const kwId = (key: string) => { const m = /^kw:(\d+)$/.exec(key); return m ? Number(m[1]) : null; };
const must = <T,>(name: string, r: { data: unknown; error: { message: string } | null }) => {
  if (r.error) throw new Error(`${name}: ${r.error.message}`);
  return (r.data ?? []) as T;
};

// ------------------------------------------------------------------------------------------------ keywords
async function kwLevel(s: SupabaseClient, level: "cat" | "sub" | "kw", parent: string | null, places: PlaceScope | null) {
  const p = { p_level: level, p_parent: level === "cat" ? null : String(parent ?? "").slice(0, 300), ...placeParams(places) };
  const [nodes, biz] = await Promise.all([s.rpc("collect_keyword_nodes", p), s.rpc("collect_keyword_biz", { ...p, p_kw_ids: null })]);
  return withBiz(must<KwNode[]>("collect_keyword_nodes", nodes), must<Biz[]>("collect_keyword_biz", biz));
}

/** Categories + the children of every open node, counted for the ticked places, in one round trip. */
export async function loadKeywordTree(open: OpenKw[], places: PlaceScope | null): Promise<Res<KwTree>> {
  const list = (Array.isArray(open) ? open : []).slice(0, 60)
    .filter((o) => o && (o.kind === "category" || o.kind === "subcategory"));
  return asAdmin(async (s) => {
    const [roots, ...kids] = await Promise.all([
      kwLevel(s, "cat", null, places),
      ...list.map((o) => kwLevel(s, o.kind === "category" ? "sub" : "kw", o.key, places)),
    ]);
    return { roots, kids: Object.fromEntries(list.map((o, i) => [o.key, kids[i]])) };
  });
}

/** Children of one category (its subcategories / keywords) or of one subcategory (its keywords). */
export async function loadKeywordChildren(node: OpenKw, places: PlaceScope | null): Promise<Res<KwNode[]>> {
  const kind = node?.kind === "subcategory" ? "subcategory" : "category";
  return asAdmin((s) => kwLevel(s, kind === "category" ? "sub" : "kw", String(node?.key ?? ""), places));
}

/** Keywords whose text contains q (flat list with the category path). */
export async function searchKeywords(q: string, places: PlaceScope | null): Promise<Res<KwNode[]>> {
  const v = cleanSearch(q);
  return asAdmin(async (s) => {
    if (!v) return [];
    const rows = must<KwNode[]>("collect_keyword_search", await s.rpc("collect_keyword_search", { p_q: v, ...placeParams(places), p_limit: 150 }));
    const ids = rows.map((r) => kwId(r.node_key)).filter((x): x is number => x !== null);
    if (!ids.length) return rows;
    const biz = await s.rpc("collect_keyword_biz", { p_level: "ids", p_parent: null, ...placeParams(places), p_kw_ids: ids });
    return withBiz(rows, must<Biz[]>("collect_keyword_biz", biz));
  });
}

// ------------------------------------------------------------------------------------------------ places
async function placeLevel(s: SupabaseClient, parent: string | null, search: string | null, kw: KwScope | null,
                          offset = 0, limit = LOC_PAGE): Promise<PlaceNode[]> {
  const [country, state] = search ? [null, null] : parent ? parent.split("|") : [null, null];
  const p = {
    p_country: country ? country.slice(0, 3) : null, p_state: state ? state.slice(0, 60) : null, p_search: search || null,
    ...kwParams(kw), p_limit: Math.min(1000, Math.max(1, limit)), p_offset: Math.max(0, Math.floor(offset) || 0),
  };
  const bizArgs = { p_country: p.p_country, p_state: p.p_state, p_loc_ids: null as number[] | null, ...kwParams(kw) };
  if (search) { // search results: the matching locations first, then their businesses
    const rows = must<PlaceNode[]>("collect_places", await s.rpc("collect_places", p));
    if (!rows.length) return rows;
    const biz = await s.rpc("collect_place_biz", { ...bizArgs, p_loc_ids: rows.map((r) => Number(r.node_key.replace(/^loc:/, ""))) });
    return withBiz(rows, must<Biz[]>("collect_place_biz", biz));
  }
  const [pl, biz] = await Promise.all([s.rpc("collect_places", p), s.rpc("collect_place_biz", bizArgs)]);
  return withBiz(must<PlaceNode[]>("collect_places", pl), must<Biz[]>("collect_place_biz", biz));
}

/** Countries + every open country / state (as many rows as were shown), counted for the ticked keywords. */
export async function loadPlaceTree(open: OpenPlace[], kw: KwScope | null): Promise<Res<PlaceTree>> {
  const list = (Array.isArray(open) ? open : []).slice(0, 40).filter((o) => o && typeof o.key === "string");
  return asAdmin(async (s) => {
    const [roots, ...kids] = await Promise.all([
      placeLevel(s, null, null, kw),
      ...list.map((o) => placeLevel(s, o.key.slice(0, 80), null, kw, 0, Math.max(LOC_PAGE, Number(o.count) || 0))),
    ]);
    return { roots, kids: Object.fromEntries(list.map((o, i) => [o.key, kids[i]])) };
  });
}

/** Next page of locations of one state. */
export async function loadPlacePage(parent: string, kw: KwScope | null, offset: number): Promise<Res<PlaceNode[]>> {
  return asAdmin((s) => placeLevel(s, String(parent).slice(0, 80), null, kw, offset));
}

export async function searchPlaces(q: string, kw: KwScope | null): Promise<Res<PlaceNode[]>> {
  const v = cleanSearch(q);
  return asAdmin(async (s) => (v ? placeLevel(s, null, v, kw) : []));
}

// ------------------------------------------------------------------------------------------------ footer + selection
/** Searches to do for the ticks (nothing ticked in a list = all of it), apps collecting, engine. */
export async function loadFooter(sel: KwScope & PlaceScope): Promise<Res<Footer>> {
  return asAdmin(async (s) => must<Footer>("collect_footer", await s.rpc("collect_footer", { ...kwParams(sel), ...placeParams(sel) })));
}

/** Saves the one selection row (mode + ticks). Team apps / the worker read it to know what to collect next. */
export async function saveSelection(sel: Selection): Promise<Res<string>> {
  return asAdmin(async (s) => {
    const r = await s.from("collect_selection").update({
      mode: sel?.mode === "picked" ? "picked" : "priority",
      kw_cats: keyList(sel?.cats), kw_subs: keyList(sel?.subs), kw_ids: idList(sel?.ids),
      states: keyList(sel?.states), loc_ids: idList(sel?.locIds), updated_at: new Date().toISOString(),
    }).eq("id", 1).select("id");
    if (r.error) throw new Error(`collect_selection: ${r.error.message}`);
    if (!r.data?.length) throw new Error("collect_selection: not saved (no admin rights on the row)");
    return "saved";
  });
}

/** Priority of every keyword under a category / subcategory, or of one keyword: High runs first; Paused = not
 *  collected (the keyword stays, nothing is deleted). Returns how many keywords changed. */
export async function setPriority(node: OpenKw, choice: PriorityChoice): Promise<Res<number>> {
  const map: Record<PriorityChoice, { p_priority: number | null; p_paused: boolean }> = {
    high: { p_priority: 3, p_paused: false }, normal: { p_priority: 2, p_paused: false },
    low: { p_priority: 1, p_paused: false }, paused: { p_priority: null, p_paused: true },
  };
  if (!map[choice]) return { error: "unknown priority" };
  const key = String(node?.key ?? "").slice(0, 300);
  const id = kwId(key);
  const scope = node?.kind === "category" ? { p_cats: [key], p_subs: null, p_ids: null }
    : node?.kind === "subcategory" ? { p_cats: null, p_subs: [key], p_ids: null }
    : id !== null ? { p_cats: null, p_subs: null, p_ids: [id] } : null;
  if (!scope) return { error: "nothing to change" };
  const { env, problem } = readPublicEnv();
  if (!env) return { error: problem ?? "configuration problem" };
  try {
    const supabase = await createClient(env);
    if (!(await isAdmin(supabase))) return { error: "no access: you are not in the admins table" };
    const { data, error } = await supabase.rpc("collect_set_keywords", { ...scope, ...map[choice] }); // admin-only in the database too
    if (error) return { error: `collect_set_keywords: ${error.message}` };
    return { data: Number(data ?? 0) };
  } catch (e) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
}

/** Re-counts collect_summary and collect_place_counts from tasks / locations (admin only, one at a time). */
export async function refreshCounts(): Promise<Res<{ seconds: number }>> {
  const { env, problem } = readPublicEnv();
  if (!env) return { error: problem ?? "configuration problem" };
  try {
    const supabase = await createClient(env);
    if (!(await isAdmin(supabase))) return { error: "no access: you are not in the admins table" };
    const { data, error } = await supabase.rpc("collect_refresh"); // writes: so only AFTER the admin check
    if (error) return { error: `collect_refresh: ${error.message}` };
    return { data: { seconds: Number((data as { seconds?: number })?.seconds ?? 0) } };
  } catch (e) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
}

// ------------------------------------------------------------------------------------------------ one place, per keyword
export type PlaceKw = {
  keyword_id: number; keyword: string; google_status: string; google_done_at: string | null; listings: number | null;
  kw_google_rows: number | null; covered_by_city: string | null; covered_km: number | null; google_error: string | null;
};

/** For one location: each ticked keyword's Google status there (done + date + found / covered by a nearby search /
 *  not done). Nothing ticked = all keywords, then only the ones that were searched there (max 100 shown). */
export async function loadPlaceKeywords(locId: number, kw: KwScope | null): Promise<Res<{ rows: PlaceKw[]; total: number; all: boolean }>> {
  const id = Number(locId);
  return asAdmin(async (s) => {
    if (!Number.isInteger(id) || id <= 0) throw new Error("bad place");
    const p = kwParams(kw);
    const all = !p.p_cats && !p.p_subs && !p.p_ids;
    let q = s.from("location_keyword_status")
      .select("keyword_id, keyword, google_status, google_done_at, listings, kw_google_rows, covered_by_city, covered_km, google_error")
      .eq("location_id", id);
    let total = 0;
    if (all) q = q.neq("google_status", "not done");
    else {
      const ks = must<{ keyword_id: number }[]>("collect_selected_keywords", await s.rpc("collect_selected_keywords", p));
      total = ks.length;
      if (!ks.length) return { rows: [], total: 0, all };
      q = q.in("keyword_id", ks.slice(0, 100).map((k) => Number(k.keyword_id)));
    }
    const rows = must<PlaceKw[]>("location_keyword_status", await q.order("keyword").limit(100));
    return { rows, total: all ? rows.length : total, all };
  });
}
