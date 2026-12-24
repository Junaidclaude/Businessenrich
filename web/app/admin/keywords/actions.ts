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

/** Form action: add an own keyword (or open the existing one with the same text). */
export async function addKeyword(formData: FormData) {
  const text = String(formData.get("text") ?? "").trim();
  const supabase = await adminClient();
  const { data, error } = await supabase.rpc("engine_keyword_id", { p_text: text });
  if (error) redirect(`/admin/keywords?error=${encodeURIComponent(error.message)}`);
  redirect(`/admin/keywords/${data}`);
}
