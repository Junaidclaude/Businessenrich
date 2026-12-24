import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { addKeyword } from "./actions";

export const dynamic = "force-dynamic";

const PAGE = 50;
type Row = {
  keyword_id: number; keyword: string; final_category_id: string | null; has_profile: boolean;
  google_done: number; google_covered: number; google_failed: number; last_done_at: string | null;
  google_rows: number; overture_rows: number;
  category_item_id: string | null; subcategory: string | null; group_id: string | null; business_category: string | null;
};

export default async function AdminKeywords({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin
  const sp = await searchParams;
  const one = (k: string) => (typeof sp[k] === "string" ? (sp[k] as string) : "");
  const q = one("q").toLowerCase().replace(/[^a-z0-9 &'-]/g, " ").trim().slice(0, 60);
  const used = one("used") !== "0";             // default: only keywords with work / data / a profile
  const page = Math.max(1, Number(one("page")) || 1);
  const err = one("error").slice(0, 300);
  const grp = /^C\d{2,3}$/.test(one("grp")) ? one("grp") : "";
  const groupsRes = await supabase.from("category_groups").select("id, name").order("sort");
  const groups = (groupsRes.data ?? []) as { id: string; name: string }[];

  let query = supabase.from("keyword_summary")
    .select("keyword_id, keyword, final_category_id, has_profile, google_done, google_covered, google_failed, last_done_at, google_rows, overture_rows, " +
            "category_item_id, subcategory, group_id, business_category",
            { count: "exact" });
  if (q) query = query.ilike("keyword", `%${q}%`);
  if (grp) query = query.eq("group_id", grp);
  if (used) query = query.or("google_done.gt.0,google_covered.gt.0,google_rows.gt.0,overture_rows.gt.0,has_profile.eq.true");
  const from = (page - 1) * PAGE;
  const res = await query.order("google_rows", { ascending: false }).order("overture_rows", { ascending: false })
    .order("keyword").range(from, from + PAGE - 1);
  const rows = (res.data ?? []) as unknown as Row[];
  const total = res.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE));
  const href = (o: Record<string, string | number>) =>
    "/admin/keywords?" + new URLSearchParams({ q, grp, used: used ? "1" : "0", page: "1", ...Object.fromEntries(Object.entries(o).map(([k, v]) => [k, String(v)])) });
  const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";

  return (
    <main className="space-y-3">
      <header>
        <h1 className="text-xl font-semibold">Keywords</h1>
        <p className="text-sm text-slate-600">
          A keyword is what Google is searched for. Each keyword belongs to one subcategory of your <Link href="/admin/category-list" className="text-blue-700 hover:underline">category list</Link>.
          Its <b>profile</b> (subcategories + name words) decides which Overture rows also count for it; without a saved
          profile it uses its own subcategory.
        </p>
      </header>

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
            <select name="used" defaultValue={used ? "1" : "0"} className={`${box} mt-1 block`}>
              <option value="1">only keywords in use</option>
              <option value="0">all keywords</option>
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

      {err && <div className="rounded bg-red-50 p-3 text-sm text-red-700">{err}</div>}
      {res.error && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {res.error.message}
        {/column|schema cache/i.test(res.error.message) && <> — has <code>engine/sql/category_list_3.sql</code> been run?</>}</div>}

      <div className="overflow-x-auto rounded-lg bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-left text-xs text-slate-500">
            <tr>
              {["Keyword", "Subcategory (your list)", "Profile", "Google: locations done", "covered", "failed", "Google rows", "Overture match", ""].map((h, i) => (
                <th key={i} className={`px-3 py-2 ${i >= 3 && i <= 7 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.keyword_id} className="border-t border-slate-100">
                <td className="px-3 py-1.5 font-medium">{r.keyword}</td>
                <td className="px-3 py-1.5 text-xs">
                  {r.category_item_id
                    ? <span title={`${r.business_category} › ${r.subcategory}`}>
                        <span className="text-slate-800">{r.subcategory}</span> <span className="text-slate-400">{r.category_item_id}</span>
                        <span className="block text-[11px] text-slate-500">{r.business_category}</span>
                      </span>
                    : <span className="text-slate-400" title={r.final_category_id ? `old category ${r.final_category_id}: nothing similar in your list` : ""}>
                        {r.final_category_id ? `not in your list (old ${r.final_category_id})` : "own keyword"}</span>}
                </td>
                <td className="px-3 py-1.5 text-xs">
                  {r.has_profile ? <span className="rounded bg-green-100 px-1.5 py-0.5 text-green-800">saved</span>
                                 : <span className="text-slate-400">default</span>}
                </td>
                <td className="px-3 py-1.5 text-right">{r.google_done.toLocaleString()}</td>
                <td className="px-3 py-1.5 text-right">{r.google_covered.toLocaleString()}</td>
                <td className="px-3 py-1.5 text-right">{r.google_failed ? <span className="text-red-700">{r.google_failed}</span> : 0}</td>
                <td className="px-3 py-1.5 text-right">{r.google_rows.toLocaleString()}</td>
                <td className="px-3 py-1.5 text-right">{r.overture_rows.toLocaleString()}</td>
                <td className="px-3 py-1.5 text-right whitespace-nowrap">
                  <Link href={`/admin/keywords/${r.keyword_id}`} className="text-blue-700 hover:underline">Profile</Link>
                  {" · "}
                  <Link href="/admin/collect" className="text-blue-700 hover:underline">Collect</Link>
                </td>
              </tr>
            ))}
            {rows.length === 0 && !res.error && (
              <tr><td colSpan={9} className="px-3 py-6 text-center text-slate-500">
                No keyword found{used ? <> in use. <Link href={href({ used: 0 })} className="text-blue-700 underline">Show all keywords</Link></> : "."}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>

      <nav className="flex items-center justify-between text-sm">
        <span className="text-slate-500">{total.toLocaleString()} keywords · page {page} of {pages}</span>
        <span className="flex gap-2">
          {page > 1 && <Link href={href({ page: page - 1 })} className="rounded border px-2 py-1">‹ Previous</Link>}
          {page < pages && <Link href={href({ page: page + 1 })} className="rounded border px-2 py-1">Next ›</Link>}
        </span>
      </nav>
    </main>
  );
}
