import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { addKeyword } from "./actions";

export const dynamic = "force-dynamic";

// Keywords = the 3rd level of YOUR category list (Business Category › Subcategory › Keyword): what Google is searched for.
const PAGE = 50;
type Row = {
  keyword_id: number; keyword: string; final_category_id: string | null; is_active: boolean; has_profile: boolean;
  google_done: number; google_covered: number; google_failed: number; last_done_at: string | null;
  google_rows: number; overture_rows: number;
  category_item_id: string | null; subcategory: string | null; group_id: string | null; business_category: string | null;
};

const SHOW = { list: "Your list + own keywords", used: "In use (searched, found or profile)", old: "Old list (switched off)" } as const;
type Show = keyof typeof SHOW;
const fmt = (n: number) => n.toLocaleString("en-US");

export default async function AdminKeywords({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin
  const sp = await searchParams;
  const one = (k: string) => (typeof sp[k] === "string" ? (sp[k] as string) : "");
  const q = one("q").toLowerCase().replace(/[^a-z0-9 &'-]/g, " ").trim().slice(0, 60);
  const show: Show = (one("show") in SHOW ? one("show") : "list") as Show;
  const page = Math.max(1, Number(one("page")) || 1);
  const err = one("error").slice(0, 300);
  const grp = /^C\d{2,3}$/.test(one("grp")) ? one("grp") : "";

  let query = supabase.from("keyword_summary")
    .select("keyword_id, keyword, final_category_id, is_active, has_profile, google_done, google_covered, google_failed, last_done_at, " +
            "google_rows, overture_rows, category_item_id, subcategory, group_id, business_category",
            { count: "exact" });
  if (q) query = query.ilike("keyword", `%${q}%`);
  if (grp) query = query.eq("group_id", grp);
  if (show === "used") query = query.or("google_done.gt.0,google_covered.gt.0,google_rows.gt.0,overture_rows.gt.0,has_profile.eq.true");
  else query = query.eq("is_active", show === "list");
  query = show === "used"
    ? query.order("google_rows", { ascending: false }).order("overture_rows", { ascending: false }).order("keyword")
    // the list order: Business Category › Subcategory › Keyword (own keywords without a subcategory first)
    : query.order("business_category", { nullsFirst: true }).order("subcategory", { nullsFirst: true }).order("keyword");
  const from = (page - 1) * PAGE;

  const head = (t: string) => supabase.from(t).select("*", { count: "exact", head: true });
  const biz = () => supabase.from("businesses").select("id", { count: "exact", head: true }).is("merged_into_id", null);
  const kws = () => supabase.from("keywords").select("id", { count: "exact", head: true }).eq("kind", "KEYWORD");
  const [groupsRes, res, nGroups, nItems, nKws, bizAll, bizWithout, kwActive, kwOld] = await Promise.all([
    supabase.from("category_groups").select("id, name").order("sort"),
    query.range(from, from + PAGE - 1),
    head("category_groups"), head("category_items"), head("category_keywords"),
    biz(), biz().is("category_item_id", null),
    kws().eq("is_active", true), kws().eq("is_active", false),
  ]);
  const groups = (groupsRes.data ?? []) as { id: string; name: string }[];
  const rows = (res.data ?? []) as unknown as Row[];
  const total = res.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE));
  const countErr = [nGroups, nItems, nKws, bizAll, bizWithout, kwActive, kwOld].find((r) => r.error)?.error?.message;
  const all = bizAll.count ?? 0, without = bizWithout.count ?? 0, withItem = all - without;
  const pct = (n: number) => (all ? `${((n / all) * 100).toFixed(1)}% of businesses` : "");
  const showCount: Record<Show, number | null> = { list: kwActive.count, used: null, old: kwOld.count };

  const href = (o: Record<string, string | number>) =>
    "/admin/keywords?" + new URLSearchParams({ q, grp, show, page: "1", ...Object.fromEntries(Object.entries(o).map(([k, v]) => [k, String(v)])) });
  const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";
  const tile = (t: string, v: number, cls = "text-slate-900", sub = "") => (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="text-xs text-slate-500">{t}</div>
      <div className={`text-2xl font-semibold tabular-nums ${cls}`}>{fmt(v)}</div>
      {sub && <div className="text-[11px] text-slate-500">{sub}</div>}
    </div>
  );
  const level = (n: number | null, label: string, cls: string) => (
    <span className={`rounded-full px-2.5 py-0.5 ${cls}`}><b className="tabular-nums">{n === null ? "–" : fmt(n)}</b> {label}</span>
  );

  return (
    <main className="space-y-4">
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold">Keywords</h1>
        <div className="flex flex-wrap items-center gap-1.5 text-sm">
          <span className="text-slate-500">Your category list:</span>
          {level(nGroups.count, "Business Categories", "bg-slate-100 text-slate-700")}
          <span className="text-slate-400" aria-hidden="true">›</span>
          {level(nItems.count, "Subcategories", "bg-slate-100 text-slate-700")}
          <span className="text-slate-400" aria-hidden="true">›</span>
          {level(nKws.count, "Keywords", "bg-indigo-100 text-indigo-800")}
          <Link href="/admin/category-list" className="ml-2 text-indigo-700 hover:underline">Open the Category list</Link>
        </div>
        <p className="text-sm text-slate-600">
          A keyword is the 3rd level of your category list and what Google is searched for. Its <b>profile</b> (subcategories
          + name words) decides which Overture rows also count for it; without a saved profile it uses its own subcategory.
        </p>
      </header>

      <section className="grid gap-3 sm:grid-cols-3">
        {tile("Businesses", all)}
        {tile("With a subcategory", withItem, "text-emerald-700", pct(withItem))}
        {tile("Without a subcategory", without, without ? "text-orange-700" : "text-slate-900", pct(without))}
      </section>
      {countErr && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not count: {countErr}</div>}

      <div className="flex flex-wrap items-end gap-3 rounded-lg bg-white p-3 shadow-sm">
        <form method="get" action="/admin/keywords" className="flex flex-wrap items-end gap-3">
          <label className="text-xs text-slate-500">Search
            <input name="q" defaultValue={q} placeholder="e.g. dental" className={`${box} mt-1 block w-56`} />
          </label>
          <label className="text-xs text-slate-500">Business Category
            <select name="grp" defaultValue={grp} className={`${box} mt-1 block w-64`}>
              <option value="">Any</option>
              {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
            </select>
          </label>
          <label className="text-xs text-slate-500">Show
            <select name="show" defaultValue={show} className={`${box} mt-1 block`}>
              {(Object.keys(SHOW) as Show[]).map((k) => (
                <option key={k} value={k}>{SHOW[k]}{showCount[k] !== null ? ` (${fmt(showCount[k]!)})` : ""}</option>
              ))}
            </select>
          </label>
          <button className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">Apply</button>
        </form>
        <form action={addKeyword} className="ml-auto flex items-end gap-2">
          <label className="text-xs text-slate-500">Add own keyword
            <input name="text" required maxLength={80} placeholder="e.g. ndis provider" className={`${box} mt-1 block w-56`} />
          </label>
          <button className="rounded border border-slate-300 px-3 py-1.5 text-sm">Add</button>
        </form>
      </div>

      {show === "old" && (
        <div className="rounded bg-slate-50 p-3 text-sm text-slate-600">
          Names from the old category list that are not in your list. They are switched off.
        </div>
      )}
      {err && <div className="rounded bg-red-50 p-3 text-sm text-red-700">{err}</div>}
      {res.error && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {res.error.message}
        {/column|schema cache/i.test(res.error.message) && <> — has <code>engine/sql/category_list_3.sql</code> been run?</>}</div>}

      <div className="overflow-x-auto rounded-lg bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              {["Business Category", "Subcategory", "Keyword", "Profile", "Google: locations done", "covered", "failed", "Google rows", "Overture match", ""].map((h, i) => (
                <th key={i} className={`px-3 py-2 ${i >= 4 && i <= 8 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.keyword_id} className="border-t border-slate-100">
                <td className="px-3 py-1.5 text-xs">
                  {r.business_category
                    ? <><span className="text-slate-700">{r.business_category}</span> <span className="text-slate-400">{r.group_id}</span></>
                    : <span className="text-slate-400">–</span>}
                </td>
                <td className="px-3 py-1.5 text-xs">
                  {r.category_item_id
                    ? <><span className="text-slate-800">{r.subcategory}</span> <span className="text-slate-400">{r.category_item_id}</span></>
                    : r.is_active
                      ? <span className="text-orange-700">own keyword · no subcategory yet</span>
                      : <span className="text-slate-400">old list{r.final_category_id ? ` (${r.final_category_id})` : ""}</span>}
                </td>
                <td className="px-3 py-1.5 font-medium">{r.keyword}</td>
                <td className="px-3 py-1.5 text-xs">
                  {r.has_profile ? <span className="rounded bg-green-100 px-1.5 py-0.5 text-green-800">saved</span>
                                 : <span className="text-slate-400">default</span>}
                </td>
                <td className="px-3 py-1.5 text-right">{fmt(r.google_done)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(r.google_covered)}</td>
                <td className="px-3 py-1.5 text-right">{r.google_failed ? <span className="text-red-700">{r.google_failed}</span> : 0}</td>
                <td className="px-3 py-1.5 text-right">{fmt(r.google_rows)}</td>
                <td className="px-3 py-1.5 text-right">{fmt(r.overture_rows)}</td>
                <td className="px-3 py-1.5 text-right whitespace-nowrap">
                  <Link href={`/admin/keywords/${r.keyword_id}`} className="text-blue-700 hover:underline">Profile</Link>
                  {" · "}
                  <Link href="/admin/collect" className="text-blue-700 hover:underline">Collect</Link>
                </td>
              </tr>
            ))}
            {rows.length === 0 && !res.error && (
              <tr><td colSpan={10} className="px-3 py-6 text-center text-slate-500">
                No keyword found{show !== "list" ? <>. <Link href={href({ show: "list" })} className="text-blue-700 underline">Show your list</Link></> : "."}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>

      <nav className="flex items-center justify-between text-sm">
        <span className="text-slate-500">{fmt(total)} keywords · page {page} of {pages}</span>
        <span className="flex gap-2">
          {page > 1 && <Link href={href({ page: page - 1 })} className="rounded border px-2 py-1">‹ Previous</Link>}
          {page < pages && <Link href={href({ page: page + 1 })} className="rounded border px-2 py-1">Next ›</Link>}
        </span>
      </nav>
    </main>
  );
}
