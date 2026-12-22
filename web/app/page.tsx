import Link from "next/link";
import { redirect } from "next/navigation";
import type { SupabaseClient } from "@supabase/supabase-js";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { PAGE_SIZE, SOURCES, hrefFor, likeText, parseFilters, safeUrl, type Filters } from "@/lib/filters";
import FilterForm from "@/components/FilterForm";
import DetailPanel from "@/components/DetailPanel";
import { signOut } from "./actions";
import { isAdmin } from "@/lib/admin";

export const dynamic = "force-dynamic";

// Columns from docs/supabase_schema.sql (+ is_business_like from loader/loader_setup.sql)
const LIST_COLUMNS =
  "id, name, state, suburb, phone, website_url, email, source, enrich_status, final_category_id, final_categories(name)";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Query = any; // a Supabase query builder (typing every filter step adds nothing here)

function applyFilters(q: Query, f: Filters, catId: string | null, withSource: boolean): Query {
  q = q.is("merged_into_id", null);
  if (f.q) q = q.ilike("name", `%${likeText(f.q)}%`);
  if (f.state) q = q.eq("state", f.state);
  if (withSource && f.source) q = q.eq("source", f.source);
  if (catId) q = q.eq("final_category_id", catId);
  // Google listings are businesses by definition; the flag itself comes only from Overture
  if (f.businessLike) q = q.or("is_business_like.eq.true,source.in.(google,both)");
  if (f.hasEmail) q = q.neq("email", "");
  if (f.hasPhone) q = q.neq("phone", "");
  if (f.hasWebsite) q = q.neq("website_url", "");
  return q;
}

async function loadCategories(supabase: SupabaseClient) {
  // 1,000 rows per request (Supabase's default limit); about 3,100 active categories
  const all: { final_id: string; name: string }[] = [];
  for (let from = 0; from < 10000; from += 1000) {
    const { data, error } = await supabase.from("final_categories").select("final_id, name")
      .eq("is_active", true).order("name").range(from, from + 999);
    if (error || !data) break;
    all.push(...data);
    if (data.length < 1000) break;
  }
  return all;
}

async function resolveCategory(supabase: SupabaseClient, cat: string): Promise<{ id: string | null; note: string | null }> {
  if (!cat) return { id: null, note: null };
  if (/^[GO][0-9]{4}$/i.test(cat)) return { id: cat.toUpperCase(), note: null };
  const { data } = await supabase.from("final_categories").select("final_id, name").ilike("name", likeText(cat)).limit(1);
  if (data?.length) return { id: data[0].final_id, note: null };
  return { id: "X0000", note: `No final category called “${cat}”.` }; // matches nothing
}

function Setup({ text }: { text: string }) {
  return (
    <main className="mx-auto max-w-2xl p-8">
      <h1 className="mb-3 text-xl font-semibold">Business viewer: setup needed</h1>
      <p className="rounded bg-amber-50 p-4 text-amber-900">{text}</p>
    </main>
  );
}

export default async function Home({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env, problem } = readPublicEnv();
  if (!env) return <Setup text={problem ?? "Configuration problem."} />;

  const supabase = await createClient(env);
  const { data: auth } = await supabase.auth.getClaims();
  if (!auth?.claims) redirect("/login");
  const userEmail = (auth.claims as { email?: string }).email ?? "logged in";

  const f = parseFilters(await searchParams);
  const [{ id: catId, note: catNote }, categories, admin] = await Promise.all([
    resolveCategory(supabase, f.cat),
    loadCategories(supabase),
    isAdmin(supabase),
  ]);

  const from = (f.page - 1) * PAGE_SIZE;
  const list = applyFilters(supabase.from("businesses").select(LIST_COLUMNS, { count: "exact" }), f, catId, true)
    .order("name", { ascending: true }).order("id", { ascending: true }).range(from, from + PAGE_SIZE - 1);
  const perSource = SOURCES.map((s) =>
    applyFilters(supabase.from("businesses").select("id", { count: "exact", head: true }), f, catId, false).eq("source", s));
  const [listRes, ...srcRes] = await Promise.all([list, ...perSource]);

  const rows = (listRes.data ?? []) as Record<string, unknown>[];
  const total: number = listRes.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const errors = [listRes.error, ...srcRes.map((r) => r.error)].filter(Boolean).map((e) => e!.message);

  let anyData = true;
  if (total === 0 && !errors.length) {
    const { count } = await supabase.from("businesses").select("id", { count: "exact", head: true }).is("merged_into_id", null);
    anyData = (count ?? 0) > 0;
  }

  const catName = (r: Record<string, unknown>) => {
    const c = r.final_categories as { name?: string } | { name?: string }[] | null;
    return (Array.isArray(c) ? c[0]?.name : c?.name) ?? "";
  };

  return (
    <main className="mx-auto max-w-[1500px] space-y-3 p-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Businesses</h1>
          <p className="text-sm text-slate-600">
            <b>{total.toLocaleString()}</b> matching
            {SOURCES.map((s, i) => (
              <span key={s} className="ml-3">
                {s}: <b>{(srcRes[i].count ?? 0).toLocaleString()}</b>
              </span>
            ))}
            <span className="ml-2 text-xs text-slate-400">(per source = current filters, any source)</span>
          </p>
        </div>
        <form action={signOut} className="flex items-center gap-3 text-sm text-slate-600">
          {admin && <Link href="/admin/locations" className="rounded bg-blue-700 px-2 py-1 text-white">Admin</Link>}
          <span>{userEmail}</span>
          <button className="rounded border border-slate-300 px-2 py-1">Sign out</button>
        </form>
      </header>

      <FilterForm f={f} categories={categories} />
      {catNote && <p className="rounded bg-amber-50 p-2 text-sm text-amber-900">{catNote}</p>}
      {f.businessLike && (
        <p className="text-xs text-slate-500">
          “business-like only” is on: Overture rows whose flag is false or empty (e.g. places without a category) are hidden; Google rows are always shown.
        </p>
      )}
      {errors.length > 0 && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700">
          Could not read from Supabase: {errors.join(" | ")}
        </div>
      )}

      {!anyData ? (
        <div className="rounded-lg bg-white p-10 text-center text-slate-500 shadow-sm">
          <p className="text-lg">No data yet.</p>
          <p className="text-sm">The businesses table is empty (or your login may not read it). Load data with the loader first.</p>
        </div>
      ) : rows.length === 0 ? (
        <div className="rounded-lg bg-white p-10 text-center text-slate-500 shadow-sm">
          No business matches these filters. <a href="/" className="text-blue-700 underline">Reset filters</a>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-100 text-left text-slate-600">
              <tr>
                {["Name", "Final category", "State", "Suburb", "Phone", "Website", "Email", "Source", "Enrich status"].map((h) => (
                  <th key={h} className="px-3 py-2 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const id = r.id as number;
                const site = safeUrl(r.website_url as string);
                return (
                  <tr key={id} className={`relative border-t border-slate-100 hover:bg-blue-50 ${f.id === id ? "bg-blue-50" : ""}`}>
                    <td className="px-3 py-1.5 font-medium">
                      {/* the whole row opens the side panel */}
                      <Link href={hrefFor(f, { id })} scroll={false} className="after:absolute after:inset-0">
                        {(r.name as string) || "(no name)"}
                      </Link>
                    </td>
                    <td className="px-3 py-1.5">{catName(r)}</td>
                    <td className="px-3 py-1.5">{r.state as string}</td>
                    <td className="px-3 py-1.5">{r.suburb as string}</td>
                    <td className="whitespace-nowrap px-3 py-1.5">{r.phone as string}</td>
                    <td className="max-w-56 truncate px-3 py-1.5">
                      {site && <a href={site} target="_blank" rel="noopener noreferrer" className="relative z-10 text-blue-700 underline">{site.replace(/^https?:\/\//, "")}</a>}
                    </td>
                    <td className="max-w-56 truncate px-3 py-1.5">{r.email as string}</td>
                    <td className="px-3 py-1.5">
                      <span className={`rounded px-1.5 py-0.5 text-xs ${r.source === "both" ? "bg-purple-100" : r.source === "google" ? "bg-green-100" : "bg-sky-100"}`}>
                        {r.source as string}
                      </span>
                    </td>
                    <td className="px-3 py-1.5 text-slate-500">{(r.enrich_status as string) || "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {total > 0 && (
        <nav className="flex items-center justify-between text-sm">
          <span className="text-slate-500">
            Page {f.page} of {pages.toLocaleString()} · rows {(from + 1).toLocaleString()}–{Math.min(from + PAGE_SIZE, total).toLocaleString()}
          </span>
          <span className="flex gap-2">
            {f.page > 1 && <Link href={hrefFor(f, { page: 1, id: null })} className="rounded border px-2 py-1">« First</Link>}
            {f.page > 1 && <Link href={hrefFor(f, { page: f.page - 1, id: null })} className="rounded border px-2 py-1">‹ Previous</Link>}
            {f.page < pages && <Link href={hrefFor(f, { page: f.page + 1, id: null })} className="rounded border px-2 py-1">Next ›</Link>}
            {f.page < pages && <Link href={hrefFor(f, { page: pages, id: null })} className="rounded border px-2 py-1">Last »</Link>}
          </span>
        </nav>
      )}

      {f.id && <DetailPanel supabase={supabase} id={f.id} closeHref={hrefFor(f, { id: null })} />}
    </main>
  );
}
