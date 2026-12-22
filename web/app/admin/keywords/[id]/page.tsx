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

  // all categories for the picker (Supabase sends max 1,000 rows per request: read in pages)
  const readCats = async () => {
    const all: Cat[] = [];
    for (let from = 0; from < 20000; from += 1000) {
      const r = await supabase.from("final_categories").select("final_id, name, is_business_like")
        .eq("is_active", true).is("duplicate_of", null).order("name").range(from, from + 999);
      if (r.error) return { data: all, error: r.error };
      all.push(...((r.data ?? []) as Cat[]));
      if ((r.data ?? []).length < 1000) break;
    }
    return { data: all, error: null as { message: string } | null };
  };
  const [kwRes, sumRes, profRes, catsRes] = await Promise.all([
    supabase.from("keywords").select("id, text, kind, final_category_id").eq("id", id).maybeSingle(),
    supabase.from("keyword_summary").select("*").eq("keyword_id", id).maybeSingle(),
    supabase.rpc("engine_keyword_profile", { p_keyword_id: id }),
    readCats(),
  ]);
  if (kwRes.error) throw new Error("keywords: " + kwRes.error.message);
  if (!kwRes.data) notFound();
  const kw = kwRes.data as { id: number; text: string; final_category_id: string | null };
  const sum = (sumRes.data ?? {}) as Record<string, number | string | boolean | null>;
  const prof = ((profRes.data ?? [])[0] ?? null) as
    { has_profile: boolean; final_category_ids: string[]; name_words: string[]; exclude_words: string[]; note: string } | null;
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
            {kw.final_category_id ? <>from the category file ({kw.final_category_id})</> : "own keyword"} ·
            profile: {prof?.has_profile ? "saved" : "default (not saved yet)"}
          </p>
        </div>
        <Link href={`/admin/locations?kw=${kw.id}`} className="rounded border border-slate-300 px-3 py-1.5 text-sm">Open in Coverage</Link>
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
                     initial={{ cats: prof?.final_category_ids ?? [], words: prof?.name_words ?? [],
                                excl: prof?.exclude_words ?? [], note: prof?.note ?? "" }} />
    </main>
  );
}
