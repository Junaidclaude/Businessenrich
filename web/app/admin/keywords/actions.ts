"use server";

// Keywords page actions. They run as the LOGGED-IN USER (publishable key + login cookie). Writing is only possible
// through the admin-only database functions engine_keyword_id and engine_save_keyword_profile_2 (YOUR category list:
// C## = a whole Business Category, G#### / O#### = one subcategory; engine/sql/category_list_3.sql).
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";

async function adminClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) throw new Error("not logged in");
  if (!(await isAdmin(supabase))) throw new Error("no access: you are not in the admins table");
  return supabase;
}

const cleanList = (xs: unknown, max: number) =>
  (Array.isArray(xs) ? xs : []).map((x) => String(x).trim()).filter(Boolean).slice(0, max);
const cleanCats = (xs: unknown) => cleanList(xs, 200).filter((x) => /^(C\d{2,3}|[GO]\d{4})$/.test(x));
const cleanWords = (xs: unknown) => cleanList(xs, 30).map((x) => x.toLowerCase().slice(0, 40));

export type Preview = {
  categories: number; by_category: number; by_name: number; total: number;
  sample: { name: string; suburb: string | null; state: string | null; via: string }[];
};

export async function previewProfile(cats: string[], words: string[], excl: string[]): Promise<{ preview?: Preview; error?: string }> {
  try {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("engine_keyword_preview_2",
      { p_items: cleanCats(cats), p_words: cleanWords(words), p_excl: cleanWords(excl) });
    if (error) return { error: error.message };
    return { preview: data as Preview };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

export async function saveProfile(keywordId: number, cats: string[], words: string[], excl: string[], note: string):
  Promise<{ result?: Record<string, unknown>; error?: string }> {
  try {
    const id = Number(keywordId);
    if (!Number.isInteger(id) || id <= 0) return { error: "bad keyword id" };
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("engine_save_keyword_profile_2", {
      p_keyword_id: id, p_items: cleanCats(cats), p_words: cleanWords(words), p_excl: cleanWords(excl),
      p_note: String(note ?? "").slice(0, 500),
    });
    if (error) return { error: error.message };
    revalidatePath(`/admin/keywords/${id}`);
    revalidatePath("/admin/keywords");
    return { result: data as Record<string, unknown> };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

/** subcategories of one Business Category (for the "add keyword" form) */
export async function listItems(group: string): Promise<{ items?: { id: string; name: string }[]; error?: string }> {
  try {
    const g = String(group ?? "").trim().toUpperCase();
    if (!/^C\d{2,3}$/.test(g)) return { items: [] };
    const supabase = await adminClient();
    const { data, error } = await supabase.from("category_items").select("id, name").eq("group_id", g).order("name").limit(1000);
    if (error) return { error: error.message };
    return { items: (data ?? []) as { id: string; name: string }[] };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

export type AddKeywordInput = { keyword: string; group?: string; newGroup?: string; item?: string; newItem?: string };
export type AddKeywordResult = { keyword_id: number; item: string; group: string; existed: boolean };

/** a search keyword UNDER a subcategory of your list (3rd level): an existing subcategory, or a new subcategory in an
 *  existing / new Business Category. One database call (add_list_keyword, engine/sql/category_keyword_1.sql). */
export async function addListKeyword(input: AddKeywordInput): Promise<{ result?: AddKeywordResult; error?: string }> {
  try {
    const clean = (s: unknown, max: number) => String(s ?? "").replace(/\s+/g, " ").trim().slice(0, max);
    const keyword = clean(input.keyword, 80);
    const item = clean(input.item, 10).toUpperCase();
    const group = clean(input.group, 5).toUpperCase();
    const newGroup = clean(input.newGroup, 80);
    const newItem = clean(input.newItem, 80);
    if (!keyword) return { error: "type the keyword" };
    if (item && !/^[GO]\d{4}$/.test(item)) return { error: "bad subcategory id" };
    if (!item && !newItem) return { error: "pick a subcategory or type a new one" };
    if (!item && !newGroup && !/^C\d{2,3}$/.test(group)) return { error: "pick a Business Category or type a new one" };
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("add_list_keyword", {
      p_text: keyword, p_item: item || null, p_group: !item && !newGroup ? group : null,
      p_new_group: !item && newGroup ? newGroup : null, p_new_item: !item ? newItem : null,
    });
    if (error) return { error: error.message };
    revalidatePath("/admin/keywords");
    revalidatePath("/admin/category-list");
    return { result: data as AddKeywordResult };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

/** Form action: add an own keyword (or open the existing one with the same text). */
export async function addKeyword(formData: FormData) {
  const text = String(formData.get("text") ?? "").trim();
  const supabase = await adminClient();
  const { data, error } = await supabase.rpc("engine_keyword_id", { p_text: text });
  if (error) redirect(`/admin/keywords?error=${encodeURIComponent(error.message)}`);
  redirect(`/admin/keywords/${data}`);
}
