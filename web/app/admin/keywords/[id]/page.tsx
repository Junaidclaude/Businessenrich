import Link from "next/link";
import { notFound } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import ProfileEditor, { type Cat } from "@/components/admin/ProfileEditor";

export const dynamic = "force-dynamic";

export default async function KeywordProfile({ params }: { params: Promise<{ id: string }> }) {
  const { id: raw } = await params;
  const id = Number(raw);
  if (!Number.isInteger(id) || id <= 0) notFound();
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin

  // YOUR category list for the picker: Business Categories (C##) + subcategories (G/O####), read in pages of 1,000
  const readCats = async () => {
    const g = await supabase.from("category_groups").select("id, name").order("sort");
    if (g.error) return { data: [] as Cat[], error: g.error };
    const gname = new Map(((g.data ?? []) as { id: string; name: string }[]).map((x) => [x.id, x.name]));
    const all: Cat[] = ((g.data ?? []) as { id: string; name: string }[]).map((x) => ({ id: x.id, name: x.name, group: "" }));
    for (let from = 0; from < 50000; from += 1000) {
      const r = await supabase.from("category_items").select("id, name, group_id").order("sort").range(from, from + 999);
      if (r.error) return { data: all, error: r.error };
      const rows = (r.data ?? []) as { id: string; name: string; group_id: string }[];
      all.push(...rows.map((x) => ({ id: x.id, name: x.name, group: gname.get(x.group_id) ?? x.group_id })));
      if (rows.length < 1000) break;
    }
    return { data: all, error: null as { message: string } | null };
  };
  const [kwRes, sumRes, profRes, catsRes] = await Promise.all([
    supabase.from("keywords").select("id, text, kind, final_category_id, category_item_id, category_items(name, category_groups(name))").eq("id", id).maybeSingle(),
    supabase.from("keyword_summary").select("*").eq("keyword_id", id).maybeSingle(),
    supabase.rpc("engine_keyword_profile_2", { p_keyword_id: id }),
    readCats(),
  ]);
  if (kwRes.error) throw new Error("keywords: " + kwRes.error.message);
  if (!kwRes.data) notFound();
  const kw = kwRes.data as unknown as { id: number; text: string; final_category_id: string | null; category_item_id: string | null;
                                        category_items: { name: string; category_groups: { name: string } | null } | null };
  const sum = (sumRes.data ?? {}) as Record<string, number | string | boolean | null>;
  const prof = ((profRes.data ?? [])[0] ?? null) as
    { has_profile: boolean; item_ids: string[]; name_words: string[]; exclude_words: string[]; note: string } | null;
  const errors = [sumRes.error?.message, profRes.error?.message, catsRes.error?.message].filter(Boolean);

  const stat = (label: string, v: unknown) => (
    <div className="rounded-lg bg-white p-3 shadow-sm">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="text-lg font-semibold">{Number(v ?? 0).toLocaleString()}</div>
    </div>
  );

  return (
    <main className="space-y-3">
      <div className="text-sm"><Link href="/admin/keywords" className="text-blue-700 hover:underline">‹ Keywords</Link></div>
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">“{kw.text}”</h1>
          <p className="text-sm text-slate-600">
            {kw.category_items
              ? <>{kw.category_items.category_groups?.name} › <b className="font-medium text-slate-800">{kw.category_items.name}</b> ({kw.category_item_id})</>
              : kw.final_category_id ? <>not in your category list (old {kw.final_category_id})</> : "own keyword"} ·
            profile: {prof?.has_profile ? "saved" : "default (not saved yet)"}
          </p>
        </div>
        <Link href="/admin/collect" className="rounded border border-slate-300 px-3 py-1.5 text-sm">Open Collect</Link>
      </header>

      {errors.length > 0 && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {errors.join(" | ")}</div>}

      <section className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {stat("Google: locations searched", sum.google_done)}
        {stat("Google: locations covered", sum.google_covered)}
        {stat("Google: failed", sum.google_failed)}
        {stat("Businesses found by Google", sum.google_rows)}
        {stat("Overture match (tagged)", sum.overture_rows)}
      </section>

      <ProfileEditor keywordId={kw.id} cats={catsRes.data}
                     initial={{ cats: prof?.item_ids ?? [], words: prof?.name_words ?? [],
                                excl: prof?.exclude_words ?? [], note: prof?.note ?? "" }} />
    </main>
  );
}
