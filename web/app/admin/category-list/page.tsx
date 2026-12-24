import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

// Category list: YOUR categories (Google-based list merged with Overture), read-only view.
// Business Category (C01) > Business Subcategory (G0001 Google / O0001 new from Overture) > Keywords.
// Filled by engine/category_list_load.py from data/categories/category_list_final.xlsx.

type Group = { id: string; name: string; source: string; items: number; google_items: number; new_items: number;
               same_items: number; similar_keywords: number };
type Kw = { keyword: string; source: string; overture_row: string; sort: number };
type Ov = { overture_id: string; overture_row: string; result: string };
type Item = { id: string; name: string; source: string; overture_same: string; note: string; sort: number; group_id: string;
              category_keywords: Kw[]; category_overture: Ov[] };

const FILTERS = { all: "All", same: "Same", similar: "Similar", new: "New from Overture" } as const;
type F = keyof typeof FILTERS;
const ITEM_SELECT = "id, name, source, overture_same, note, sort, group_id, " +
                    "category_keywords(keyword, source, overture_row, sort), category_overture(overture_id, overture_row, result)";

const like = (s: string) => s.replace(/[\\%_,()]/g, " ").trim();

export default async function CategoryList({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const one = (k: string) => (Array.isArray(sp[k]) ? sp[k]![0] : (sp[k] as string | undefined) ?? "").trim();
  const q = one("q").slice(0, 80);
  const f: F = (one("f") in FILTERS ? one("f") : "all") as F;
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the admin layout already checked env, login and admin

  const groupsRes = await supabase.from("category_group_summary").select("*").order("sort");
  const groups = (groupsRes.data ?? []) as Group[];
  const g = groups.find((x) => x.id === one("g")) ?? (q ? null : groups[0]);

  let items: Item[] = [];
  let error = groupsRes.error?.message ?? "";
  if (q) {
    // search: subcategory name or any keyword, across all business categories
    const t = like(q);
    const [byName, byKw] = await Promise.all([
      supabase.from("category_items").select("id").ilike("name", `%${t}%`).limit(300),
      supabase.from("category_keywords").select("item_id").ilike("keyword", `%${t}%`).limit(300),
    ]);
    const ids = [...new Set([...(byName.data ?? []).map((r) => r.id as string), ...(byKw.data ?? []).map((r) => r.item_id as string)])].slice(0, 300);
    if (ids.length) {
      const r = await supabase.from("category_items").select(ITEM_SELECT).in("id", ids).order("sort");
      items = (r.data ?? []) as unknown as Item[];
      error ||= r.error?.message ?? "";
    }
  } else if (g) {
    const r = await supabase.from("category_items").select(ITEM_SELECT).eq("group_id", g.id).order("sort");
    items = (r.data ?? []) as unknown as Item[];
    error ||= r.error?.message ?? "";
  }
  const hasSimilar = (i: Item) => i.category_keywords.some((k) => k.source === "similar");
  const shown = items.filter((i) => f === "all" || (f === "same" && i.overture_same) || (f === "similar" && hasSimilar(i)) ||
                                    (f === "new" && i.source === "overture"));
  const groupName = Object.fromEntries(groups.map((x) => [x.id, x.name]));
  const tot = groups.reduce((a, x) => ({ items: a.items + x.items, newg: a.newg + (x.source === "overture" ? 1 : 0),
                                         same: a.same + x.same_items, similar: a.similar + x.similar_keywords,
                                         newi: a.newi + x.new_items }), { items: 0, newg: 0, same: 0, similar: 0, newi: 0 });
  const href = (o: { g?: string; q?: string; f?: F }) => {
    const p = new URLSearchParams();
    if (o.g) p.set("g", o.g);
    if (o.q) p.set("q", o.q);
    if (o.f && o.f !== "all") p.set("f", o.f);
    const s = p.toString();
    return "/admin/category-list" + (s ? `?${s}` : "");
  };

  return (
    <main className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Category list</h1>
          <p className="text-sm text-slate-500">
            <b className="text-slate-800">{groups.length}</b> business categories ({tot.newg} new from Overture) ·{" "}
            <b className="text-slate-800">{tot.items.toLocaleString()}</b> subcategories · your Google list merged with Overture
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs font-medium">
          <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-emerald-800">Same {tot.same}</span>
          <span className="rounded-full bg-amber-100 px-2.5 py-1 text-amber-800">Similar {tot.similar}</span>
          <span className="rounded-full bg-sky-100 px-2.5 py-1 text-sky-800">New from Overture {tot.newi.toLocaleString()}</span>
        </div>
      </header>

      {error && (
        <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">
          Could not read the category list: {error}
          {/does not exist|schema cache/i.test(error) && <> — has <code>engine/sql/category_list_1.sql</code> been run?</>}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
        {/* ---------- left: search + business categories ---------- */}
        <aside className="space-y-3 lg:sticky lg:top-6 lg:self-start">
          <form method="get" action="/admin/category-list" className="flex gap-2">
            <input name="q" defaultValue={q} placeholder="Search subcategory or keyword…"
                   className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100" />
            <button className="rounded-lg bg-indigo-600 px-3 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">Find</button>
          </form>
          <nav className="max-h-[calc(100vh-14rem)] overflow-y-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-sm [scrollbar-width:thin]">
            {groups.map((x, i) => (
              <div key={x.id}>
                {i > 0 && x.source === "overture" && groups[i - 1].source !== "overture" && (
                  <div className="mx-2 mb-1 mt-3 border-t border-slate-100 pt-2 text-[10px] font-bold uppercase tracking-wider text-sky-700">New from Overture</div>
                )}
                <Link href={href({ g: x.id })}
                      className={`flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-sm ${!q && g?.id === x.id ? "bg-indigo-50 font-semibold text-indigo-800 ring-1 ring-indigo-200" : "text-slate-700 hover:bg-slate-50"}`}>
                  <span className="w-9 shrink-0 font-mono text-[11px] text-slate-400">{x.id}</span>
                  <span className="min-w-0 flex-1 truncate" title={x.name}>{x.name}</span>
                  <span className="shrink-0 rounded-full bg-slate-100 px-1.5 text-[11px] tabular-nums text-slate-600">{x.items}</span>
                </Link>
              </div>
            ))}
          </nav>
        </aside>

        {/* ---------- right: subcategories + keywords ---------- */}
        <section className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <div className="min-w-0">
              {q ? (
                <h2 className="text-lg font-bold text-slate-900">Search: “{q}” <span className="text-sm font-normal text-slate-500">{items.length} subcategories</span>
                  <Link href={href({ g: g?.id })} className="ml-3 text-sm font-medium text-indigo-600 hover:underline">clear</Link></h2>
              ) : g ? (
                <>
                  <h2 className="truncate text-lg font-bold text-slate-900">
                    <span className="mr-2 font-mono text-sm text-slate-400">{g.id}</span>{g.name}
                    {g.source === "overture" && <span className="ml-2 rounded-full bg-sky-100 px-2 py-0.5 align-middle text-[11px] font-semibold text-sky-800">new from Overture</span>}
                  </h2>
                  <p className="text-xs text-slate-500">{g.items} subcategories · {g.google_items} from Google · {g.new_items} new from Overture · {g.same_items} same · {g.similar_keywords} similar keywords</p>
                </>
              ) : null}
            </div>
            <div className="flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-sm">
              {(Object.keys(FILTERS) as F[]).map((k) => (
                <Link key={k} href={href({ g: q ? undefined : g?.id, q, f: k })}
                      className={`rounded-md px-2.5 py-1 ${f === k ? "bg-white font-semibold text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}>{FILTERS[k]}</Link>
              ))}
            </div>
          </div>

          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
            <div className="max-h-[calc(100vh-16rem)] overflow-auto [scrollbar-color:#a5b4fc_#f1f5f9]">
              <table className="w-full min-w-[760px] border-separate border-spacing-0 text-sm">
                <thead className="text-left text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    {["Business Subcategory", "Keywords", "Match", "Overture"].map((h) => (
                      <th key={h} className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-4 py-2.5">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {shown.map((i) => {
                    const kws = [...i.category_keywords].sort((a, b) => a.sort - b.sort);
                    const td = "border-b border-slate-100 px-4 py-2.5 align-top";
                    return (
                      <tr key={i.id} className="hover:bg-slate-50/70">
                        <td className={td}>
                          <div className="font-semibold text-slate-900">{i.name}</div>
                          <div className="font-mono text-[11px] text-slate-400">{i.id}{q && <> · {groupName[i.group_id]}</>}</div>
                        </td>
                        <td className={td}>
                          <div className="flex flex-wrap gap-1">
                            {kws.map((k) => (
                              <span key={k.keyword} title={k.source === "similar" ? `similar from Overture ${k.overture_row}` : k.source === "overture" ? "Overture name" : "Google keyword"}
                                    className={`rounded-md px-1.5 py-0.5 text-xs ${k.source === "similar" ? "bg-amber-100 text-amber-900" : k.source === "overture" ? "bg-sky-50 text-sky-800" : "bg-slate-100 text-slate-700"}`}>
                                {k.keyword}{k.source === "similar" && <span className="ml-1 font-mono text-[10px] text-amber-700">{k.overture_row}</span>}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className={`${td} whitespace-nowrap`}>
                          <div className="flex flex-col items-start gap-1">
                            {i.source === "overture" && <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[11px] font-semibold text-sky-800">New from Overture</span>}
                            {i.overture_same && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">Same · {i.overture_same}</span>}
                            {hasSimilar(i) && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">Similar</span>}
                            {i.source === "google" && !i.overture_same && !hasSimilar(i) && <span className="text-xs text-slate-400">Google only</span>}
                          </div>
                        </td>
                        <td className={td}>
                          <div className="space-y-0.5">
                            {i.category_overture.map((o) => (
                              <div key={o.overture_id} className="whitespace-nowrap font-mono text-[11px] text-slate-500" title={`result: ${o.result}`}>
                                {o.overture_row} · {o.overture_id}
                              </div>
                            ))}
                          </div>
                          {i.note && <div className="mt-1 max-w-xs text-[11px] text-slate-400">{i.note}</div>}
                        </td>
                      </tr>
                    );
                  })}
                  {!shown.length && !error && (
                    <tr><td colSpan={4} className="px-4 py-12 text-center text-sm text-slate-500">
                      {q ? "Nothing found." : "No subcategory with this filter here."}
                    </td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
