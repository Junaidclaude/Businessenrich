"use server";

// Categories page actions. They run as the LOGGED-IN USER (publishable key + login cookie); the database functions
// check admin again (engine/sql/category_1.sql). No secret key here.
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import {
  uniqueSuggestions, type ApplyResult, type GoogleCat, type KeywordCat, type PickTarget, type TreeNode,
} from "@/lib/categories";

type Res<T> = { data?: T; error?: string };

async function adminClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  if (!(await isAdmin(supabase))) throw new Error("no access: you are not in the admins table");
  return supabase;
}

async function run<T>(work: (s: Awaited<ReturnType<typeof adminClient>>) => Promise<T>): Promise<Res<T>> {
  try {
    return { data: await work(await adminClient()) };
  } catch (e) {
    return { error: e instanceof Error ? e.message : String(e) };
  }
}

const finalId = (x: unknown) => { const s = String(x ?? "").trim(); return /^[GO]\d{3,6}$/.test(s) ? s : null; };

/** the review lists + the whole category structure */
export async function loadCategories(): Promise<Res<{ google: GoogleCat[]; keywords: KeywordCat[]; tree: TreeNode[] }>> {
  return run(async (s) => {
    const [g, k, t] = await Promise.all([s.rpc("google_category_list"), s.rpc("google_keyword_list"), s.rpc("category_tree_compact")]); // one value: the API returns at most 1,000 rows
    if (g.error) throw new Error(`google_category_list: ${g.error.message}`);
    if (k.error) throw new Error(`google_keyword_list: ${k.error.message}`);
    if (t.error) throw new Error(`category_tree_compact: ${t.error.message}`);
    const num = (x: unknown) => Number(x ?? 0);
    type TreeRow = [string, string | null, number, string, string | null, string, number, number?]; // see category_tree_compact
    return {
      google: ((g.data ?? []) as GoogleCat[]).map((r) => ({
        ...r, businesses: num(r.businesses), no_category: num(r.no_category), auto_set: num(r.auto_set),
        suggestions: uniqueSuggestions(r.suggestions),
      })),
      keywords: ((k.data ?? []) as KeywordCat[]).map((r) => ({
        ...r, keyword_id: num(r.keyword_id), businesses: num(r.businesses), no_category: num(r.no_category),
        suggestions: uniqueSuggestions(r.suggestions),
      })),
      tree: (Array.isArray(t.data) ? (t.data as TreeRow[]) : []).map(([key, parent, level, name, final_id, family, businesses, keyword]) => ({
        key, parent, level: (level === 1 || level === 2 ? level : 3) as TreeNode["level"],
        name, final_id, family: family === "google" ? "google" : "overture", businesses: num(businesses), keyword: keyword === 1,
      })),
    };
  });
}

/** admin choice: this Google category text means our category `final_id`; applies at once */
export async function setGoogleCategory(google: string, final_id: string): Promise<Res<ApplyResult>> {
  const g = String(google ?? "").trim().slice(0, 300);
  const f = finalId(final_id);
  if (!g || !f) return { error: "pick a category first" };
  return run(async (s) => {
    const { data, error } = await s.rpc("set_google_category_map", { p_google: g, p_final_id: f });
    if (error) throw new Error(`set_google_category_map: ${error.message}`);
    return data as ApplyResult;
  });
}

/** admin choice: businesses found by this own keyword that still have no category get `final_id`; applies at once */
export async function setKeywordDefault(keyword_id: number, final_id: string): Promise<Res<ApplyResult>> {
  const id = Number(keyword_id);
  const f = finalId(final_id);
  if (!Number.isInteger(id) || id <= 0 || !f) return { error: "pick a category first" };
  return run(async (s) => {
    const { data, error } = await s.rpc("set_keyword_default_category", { p_keyword_id: id, p_final_id: f });
    if (error) throw new Error(`set_keyword_default_category: ${error.message}`);
    return data as ApplyResult;
  });
}

/** the automatic run (category_4.sql): new Google category texts get their own category in the right Main / Sub,
 *  then every business gets its category. The engine runs the same after each Google run. */
export async function applyCategories(): Promise<Res<ApplyResult>> {
  return run(async (s) => {
    const { data, error } = await s.rpc("auto_categorize");
    if (error) throw new Error(`auto_categorize: ${error.message}`);
    return data as ApplyResult;
  });
}

/** admin: a new category under a Main or Sub node (it also becomes a keyword), then use it for `target` */
export async function createCategory(parentKey: string, name: string, target: PickTarget): Promise<Res<ApplyResult & { final_id: string }>> {
  const key = String(parentKey ?? "").slice(0, 300);
  const text = String(name ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
  if (!/^(g:[GO]\d{4}|o:[a-z0-9_ >]+)$/.test(key)) return { error: "pick where the new category goes" };
  if (text.length < 2) return { error: "type a name (at least 2 letters)" };
  return run(async (s) => {
    const made = await s.rpc("add_category", { p_parent_key: key, p_name: text });
    if (made.error) throw new Error(`add_category: ${made.error.message}`);
    const id = String((made.data as { final_id?: string } | null)?.final_id ?? "");
    if (!finalId(id)) throw new Error("add_category: no id came back");
    const used = target.kind === "google"
      ? await s.rpc("set_google_category_map", { p_google: String(target.text).slice(0, 300), p_final_id: id })
      : await s.rpc("set_keyword_default_category", { p_keyword_id: Number(target.id), p_final_id: id });
    if (used.error) throw new Error(`category ${id} was created, but using it failed: ${used.error.message}`);
    return { ...(used.data as ApplyResult), final_id: id };
  });
}

// ================================================================================================================
// NEW category list (category_items / category_groups; engine/sql/category_list_3.sql). The page uses these.
// ================================================================================================================
export type NGroup = { id: string; name: string };
export type NItem = { id: string; name: string; group_id: string; source: string; kw: string[] };
export type NGoogle = { google_category: string; text_key: string; businesses: number; no_category: number;
                        item_id: string | null; items: number; chosen_item_id: string | null };
export type NKeyword = { keyword_id: number; keyword: string; category_item_id: string | null; businesses: number; no_category: number };
export type NTotals = { all: number; with_item: number; without: number };
export type NData = { groups: NGroup[]; items: NItem[]; google: NGoogle[]; keywords: NKeyword[]; totals: NTotals };

const itemId = (x: unknown) => { const s = String(x ?? "").trim().toUpperCase(); return /^[GO]\d{4}$/.test(s) ? s : null; };

/** everything the Categories page needs (pages of 1,000 rows: the API sends at most 1,000 at a time) */
export async function loadCategoryMap(): Promise<Res<NData>> {
  return run(async (s) => {
    const pages = async <T,>(table: string, select: string, order: string): Promise<T[]> => {
      const all: T[] = [];
      for (let from = 0; from < 50000; from += 1000) {
        const r = await s.from(table).select(select).order(order).range(from, from + 999);
        if (r.error) throw new Error(`${table}: ${r.error.message}`);
        all.push(...((r.data ?? []) as T[]));
        if ((r.data ?? []).length < 1000) break;
      }
      return all;
    };
    const biz = () => s.from("businesses").select("id", { count: "exact", head: true }).is("merged_into_id", null);
    const [groups, items, kws, g, k, all, without] = await Promise.all([
      pages<NGroup>("category_groups", "id, name", "sort"),
      pages<Omit<NItem, "kw">>("category_items", "id, name, group_id, source", "sort"),
      pages<{ item_id: string; keyword: string }>("category_keywords", "item_id, keyword", "id"),
      s.from("google_category_items").select("*").order("businesses", { ascending: false }).limit(1000),
      s.from("keyword_google_items").select("*").order("businesses", { ascending: false }).limit(1000),
      biz(),
      biz().is("category_item_id", null),
    ]);
    if (g.error) throw new Error(`google_category_items: ${g.error.message}`);
    if (k.error) throw new Error(`keyword_google_items: ${k.error.message}`);
    if (all.error || without.error) throw new Error(`businesses: ${(all.error ?? without.error)!.message}`);
    const kwOf = new Map<string, string[]>();
    for (const x of kws) (kwOf.get(x.item_id) ?? kwOf.set(x.item_id, []).get(x.item_id)!).push(x.keyword);
    const a = all.count ?? 0, w = without.count ?? 0;
    return {
      groups,
      items: items.map((i) => ({ ...i, kw: (kwOf.get(i.id) ?? []).filter((x) => x.toLowerCase() !== i.name.toLowerCase()) })),
      google: (g.data ?? []) as NGoogle[],
      keywords: (k.data ?? []) as NKeyword[],
      totals: { all: a, with_item: a - w, without: w },
    };
  });
}

/** admin: this Google category text = subcategory `item` (businesses with this text change at once, logged) */
export async function setGoogleItem(google: string, item: string): Promise<Res<{ changed: number }>> {
  const g = String(google ?? "").trim().slice(0, 300);
  const i = itemId(item);
  if (!g || !i) return { error: "pick a subcategory first" };
  return run(async (s) => {
    const { data, error } = await s.rpc("set_google_category_item", { p_google: g, p_item: i });
    if (error) throw new Error(`set_google_category_item: ${error.message}`);
    return data as { changed: number };
  });
}

/** admin: own search word -> subcategory (its Google businesses WITHOUT a subcategory get it, logged) */
export async function setKeywordItem(keyword_id: number, item: string): Promise<Res<{ changed: number }>> {
  const id = Number(keyword_id);
  const i = itemId(item);
  if (!Number.isInteger(id) || id <= 0 || !i) return { error: "pick a subcategory first" };
  return run(async (s) => {
    const { data, error } = await s.rpc("set_keyword_item", { p_keyword_id: id, p_item: i });
    if (error) throw new Error(`set_keyword_item: ${error.message}`);
    return data as { changed: number };
  });
}

/** admin: a new subcategory inside a Business Category (it also gets itself as keyword), returns its id */
export async function addItem(group: string, name: string): Promise<Res<{ id: string; existed: boolean }>> {
  const g = String(group ?? "").trim().toUpperCase();
  const text = String(name ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
  if (!/^C\d{2,3}$/.test(g)) return { error: "pick the Business Category first" };
  if (text.length < 2) return { error: "type a name (at least 2 letters)" };
  return run(async (s) => {
    const { data, error } = await s.rpc("add_category_item", { p_group: g, p_name: text });
    if (error) throw new Error(`add_category_item: ${error.message}`);
    return data as { id: string; existed: boolean };
  });
}
