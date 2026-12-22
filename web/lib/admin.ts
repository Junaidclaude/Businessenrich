// Admin helpers. Everything here runs as the LOGGED-IN USER (publishable key + login cookie), so Row Level
// Security and the admin policies decide what is allowed. The secret key is never used in web/.
import type { SupabaseClient } from "@supabase/supabase-js";

export const ADMIN_PAGE_SIZE = 50;
export const OVERTURE_STATUSES = ["not done", "queued", "running", "done"] as const;
// Google status is per location AND keyword (tasks table); "covered" = a nearby search of the same keyword reached it
export const GOOGLE_STATUSES = ["not done", "queued", "running", "done", "covered", "failed"] as const;
export const JOB_TYPES = ["overture", "google", "both"] as const;
export type JobType = (typeof JOB_TYPES)[number];
export const ONLINE_SECONDS = 60; // heartbeat younger than this = engine online
// Google estimate per location (Phase C test: 1-11 min Google + 4-12 min websites; ~0.25 MB per location)
export const GOOGLE_MIN_LOW = 8, GOOGLE_MIN_HIGH = 25, GOOGLE_MB_PER_LOCATION = 0.3;

export type LocFilter = { country: string; state: string; q: string; ov: string; gg: string; kw?: string };
export type Selection = { ids?: number[]; filter?: LocFilter };

type SP = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();

export function parseLocFilter(sp: SP): LocFilter & { page: number } {
  const ov = one(sp.ov);
  const gg = one(sp.gg);
  return {
    country: one(sp.country).toUpperCase().slice(0, 3),
    state: one(sp.state).slice(0, 60),
    // letters, digits, space, ' and - only: safe inside PostgREST or(...) and ILIKE (no wildcards from the user)
    q: one(sp.q).replace(/[^\p{L}\p{N} '\-]/gu, "").trim().slice(0, 60),
    ov: (OVERTURE_STATUSES as readonly string[]).includes(ov) ? ov : "",
    gg: (GOOGLE_STATUSES as readonly string[]).includes(gg) ? gg : "",
    kw: one(sp.kw).replace(/\D/g, "").slice(0, 12), // keyword id (digits only)
    page: Math.max(1, Number.parseInt(one(sp.page) || "1", 10) || 1),
  };
}

export function locHref(f: LocFilter & { page?: number }, change: Partial<LocFilter & { page: number }> = {}): string {
  const g = { ...f, ...change };
  const p = new URLSearchParams();
  if (g.country) p.set("country", g.country);
  if (g.state) p.set("state", g.state);
  if (g.q) p.set("q", g.q);
  if (g.ov) p.set("ov", g.ov);
  if (g.gg) p.set("gg", g.gg);
  if (g.kw) p.set("kw", g.kw);
  if (g.page && g.page > 1) p.set("page", String(g.page));
  const s = p.toString();
  return "/admin/locations" + (s ? "?" + s : "");
}

/** Escape % and _ so the search is literal inside ILIKE. */
export function likeText(s: string): string {
  return s.replace(/[\\%_]/g, (c) => "\\" + c);
}

/** RPC parameters for a selection (ids OR the same filter as the locations page). The keyword decides what
 *  the Google filter means (Google status is per location AND keyword). */
export function selectionParams(sel: Selection, keywordId: number | null = null) {
  if (sel.ids && sel.ids.length) return { p_ids: sel.ids, p_keyword_id: keywordId };
  const f = sel.filter ?? { country: "", state: "", q: "", ov: "", gg: "" };
  return {
    p_ids: null,
    p_country: f.country || null,
    p_state: f.state || null,
    p_search: f.q ? likeText(f.q) : null,
    p_overture: f.ov || null,
    p_google: f.gg || null,
    p_keyword_id: keywordId,
  };
}

export async function isAdmin(supabase: SupabaseClient): Promise<boolean> {
  return (await checkAdmin(supabase)).admin;
}

/** admin = true/false; error = the check itself failed (network, expired login ...), which is NOT "not an admin". */
export async function checkAdmin(supabase: SupabaseClient): Promise<{ admin: boolean; error: string | null }> {
  const { data, error } = await supabase.rpc("is_admin");
  if (error) return { admin: false, error: `${error.code ?? ""} ${error.message}`.trim() };
  return { admin: data === true, error: null };
}

// ------------------------------------------------------------------------------------------------ tiles
export type Box = [number, number, number, number]; // W, S, E, N
const r4 = (x: number) => Math.round(x * 10000) / 10000;

/** Same as overture_collector.make_tiles: as few tiles as possible, each at most maxW x maxH degrees. */
export function makeTiles(b: Box, maxW: number, maxH: number): Box[] {
  const [w, s, e, n] = b;
  const nx = Math.max(1, Math.ceil((e - w) / maxW - 1e-9));
  const ny = Math.max(1, Math.ceil((n - s) / maxH - 1e-9));
  const dx = (e - w) / nx, dy = (n - s) / ny;
  const out: Box[] = [];
  for (let j = 0; j < ny; j++)
    for (let i = 0; i < nx; i++)
      out.push([r4(w + i * dx), r4(s + j * dy), i < nx - 1 ? r4(w + (i + 1) * dx) : e, j < ny - 1 ? r4(s + (j + 1) * dy) : n]);
  return out;
}

export function contains(big: Box, t: Box): boolean {
  return big[0] <= t[0] && big[1] <= t[1] && t[2] <= big[2] && t[3] <= big[3];
}

// ------------------------------------------------------------------------------------------------ estimate
export type CountryEstimate = {
  country: string; locations: number; overtureDone: number; notDone: number; forBbox: number;
  bbox: Box | null; tilesTotal: number; tilesAlreadyDone: number; tilesNeeded: number;
  minutesLow: number; minutesHigh: number; expectedRows: number; expectedMb: number; rowsBasis: string;
  googleTodo: number;
};
export type Estimate = {
  ok: boolean; reason: string; type: JobType; locations: number; countries: CountryEstimate[];
  tilesNeeded: number; tilesAlreadyDone: number; minutesLow: number; minutesHigh: number;
  dbSizeMb: number; expectedMb: number; dbAfterMb: number; limitMb: number; google: string; madeAt: string;
  keyword: string; googleTodo: number; googleSkipped: number; googleMinLow: number; googleMinHigh: number; googleMb: number;
};

type Settings = {
  size_limit_mb: number; max_tile_w: number; max_tile_h: number; margin_deg: number;
  est_startup_min_per_tile: number; est_data_min_full_tile: number; est_mb_per_1000_rows: number;
  est_rows_per_location: number;
};
type InputRow = {
  country: string; locations: number; overture_done: number; not_done: number; not_done_for_bbox: number;
  min_lat: number | null; max_lat: number | null; min_lng: number | null; max_lng: number | null;
  locations_in_bbox_not_done: number; avg_rows_per_done_location: number | null; google_todo: number;
};

/** The Run panel's ESTIMATE. Read-only. The worker checks the real size again before it loads anything. */
export async function makeEstimate(supabase: SupabaseClient, sel: Selection, type: JobType,
                                   kw: { id: number | null; text: string } = { id: null, text: "" }): Promise<Estimate> {
  const [st, size, tiles] = await Promise.all([
    supabase.from("engine_settings").select("*").eq("id", 1).single(),
    supabase.rpc("engine_db_size_mb"),
    supabase.from("overture_tiles").select("country, w, s, e, n"),
  ]);
  if (st.error) throw new Error("engine_settings: " + st.error.message);
  if (size.error) throw new Error("database size: " + size.error.message);
  if (tiles.error) throw new Error("overture_tiles: " + tiles.error.message);
  const s = st.data as Settings;
  const margin = Number(s.margin_deg);
  const inp = await supabase.rpc("engine_estimate_input", { ...selectionParams(sel, kw.id), p_margin: margin });
  if (inp.error) throw new Error("estimate: " + inp.error.message);
  const rows = (inp.data ?? []) as InputRow[];
  const limit = Math.min(400, Number(s.size_limit_mb));
  const dbSize = Number(size.data);
  const doOverture = type === "overture" || type === "both";
  const done = (tiles.data ?? []) as { country: string; w: number; s: number; e: number; n: number }[];

  const countries: CountryEstimate[] = rows.map((r) => {
    const c: CountryEstimate = {
      country: r.country, locations: r.locations, overtureDone: r.overture_done, notDone: r.not_done,
      forBbox: r.not_done_for_bbox, bbox: null, tilesTotal: 0, tilesAlreadyDone: 0, tilesNeeded: 0,
      minutesLow: 0, minutesHigh: 0, expectedRows: 0, expectedMb: 0, rowsBasis: "",
      // a NEW keyword (no id yet) has never been searched anywhere: every location is still to do
      googleTodo: type === "overture" ? 0 : kw.id ? Number(r.google_todo) : r.locations,
    };
    if (!doOverture || r.not_done === 0 || r.min_lat === null || r.min_lng === null || r.max_lat === null || r.max_lng === null) return c;
    c.bbox = [r4(r.min_lng - margin), r4(r.min_lat - margin), r4(r.max_lng + margin), r4(r.max_lat + margin)];
    const ts = makeTiles(c.bbox, Number(s.max_tile_w), Number(s.max_tile_h));
    c.tilesTotal = ts.length;
    for (const t of ts) {
      const covered = done.some((d) => d.country === r.country && contains([d.w, d.s, d.e, d.n], t));
      if (covered) { c.tilesAlreadyDone++; continue; }
      c.tilesNeeded++;
      const data = Number(s.est_data_min_full_tile) * ((t[2] - t[0]) * (t[3] - t[1])) / (3.5 * 2.5);
      c.minutesLow += Number(s.est_startup_min_per_tile) + 0.5 * data;
      c.minutesHigh += Number(s.est_startup_min_per_tile) + 2 * data;
    }
    const per = r.avg_rows_per_done_location ? Number(r.avg_rows_per_done_location) : Number(s.est_rows_per_location);
    c.rowsBasis = r.avg_rows_per_done_location
      ? `${per} rows per location (average of finished ${r.country} locations)`
      : `${per} rows per location (setting; no finished ${r.country} location yet)`;
    c.expectedRows = Math.round(r.locations_in_bbox_not_done * per);
    c.expectedMb = Math.round((c.expectedRows * Number(s.est_mb_per_1000_rows)) / 100) / 10;
    return c;
  });

  const sum = (k: keyof CountryEstimate) => countries.reduce((a, c) => a + (c[k] as number), 0);
  const locations = sum("locations");
  const googleTodo = sum("googleTodo");
  const googleMb = Math.round(googleTodo * GOOGLE_MB_PER_LOCATION * 10) / 10;
  const expectedMb = Math.round((sum("expectedMb") + googleMb) * 10) / 10;
  const dbAfter = Math.round((dbSize + expectedMb) * 10) / 10;
  let ok = true, reason = "";
  if (locations === 0) { ok = false; reason = "No locations selected."; }
  else if (type !== "overture" && !kw.text) { ok = false; reason = "A Google job needs a keyword: choose one in the Run panel."; }
  else if (locations > 20000) {
    ok = false;
    reason = `Too many locations in one job: ${locations.toLocaleString()} selected, at most 20,000 per job ` +
      `(this is a job-size rule, not the database limit). Choose a country and a state first.`;
  }
  else if (dbAfter > limit) {
    ok = false;
    reason = `Database limit: now ${dbSize} MB + about ${expectedMb} MB for this job = ${dbAfter} MB, above the ` +
      `${limit} MB limit. Select fewer locations (e.g. one state or a few cities). Nothing needs to be deleted.`;
  }
  return {
    ok, reason, type, locations, countries,
    tilesNeeded: sum("tilesNeeded"), tilesAlreadyDone: sum("tilesAlreadyDone"),
    minutesLow: Math.round(sum("minutesLow")), minutesHigh: Math.round(sum("minutesHigh")),
    dbSizeMb: dbSize, expectedMb, dbAfterMb: dbAfter, limitMb: limit,
    google: type === "overture" ? "" :
      `Google "${kw.text}": ${googleTodo.toLocaleString()} location(s) to search, ${(locations - googleTodo).toLocaleString()} ` +
      `already done or covered for this keyword (skipped). About ${googleTodo * GOOGLE_MIN_LOW}-${googleTodo * GOOGLE_MIN_HIGH} min ` +
      `(Chrome on your PC + polite website visits), about ${googleMb} MB.`,
    madeAt: new Date().toISOString(),
    keyword: kw.text, googleTodo, googleSkipped: type === "overture" ? 0 : locations - googleTodo,
    googleMinLow: googleTodo * GOOGLE_MIN_LOW, googleMinHigh: googleTodo * GOOGLE_MIN_HIGH, googleMb,
  };
}
