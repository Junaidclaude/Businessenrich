import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import {
  ENRICH, PAGE_SIZES, SORTS, SOURCES, companiesHref, parseCompanyFilters, safeUrl, type CompanyFilters,
} from "@/lib/companies";
import { applyFilters, order, realPeopleCount, selectFor, type CompanyRow as Row } from "@/lib/companiesQuery";
import { EMAIL_FILTERS, MATCH_FILTERS, type EmailFilter, type MatchFilter } from "@/lib/emailCheck";
import { Avatar, SocialIcons, SourceBadge } from "@/components/companies/Bits";
import FilterShell from "@/components/companies/FilterShell";
import ColumnPicker from "@/components/companies/ColumnPicker";
import { COLUMNS, DEFAULT_COLS, chosenColumns, columnSelect } from "@/components/companies/columns";
import { Suspense } from "react";
import ListBar, { RowCheck, SelectAll } from "@/components/lists/ListBar";
import { addToList, removeFromList } from "@/app/(main)/lists/actions";
import { validateCompanies } from "@/app/admin/emails/actions";
import { isAdmin } from "@/lib/admin";

export const dynamic = "force-dynamic";

/** page numbers around the current one: 1 … 4 5 [6] 7 8 … 40 */
function pageList(page: number, pages: number): (number | "…")[] {
  const out: (number | "…")[] = [];
  for (let p = 1; p <= pages; p++) {
    if (p === 1 || p === pages || Math.abs(p - page) <= 2) out.push(p);
    else if (out[out.length - 1] !== "…") out.push("…");
  }
  return out;
}

export default async function Companies({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env and login
  const sp = await searchParams;
  const f = parseCompanyFilters(sp);
  const msg = (Array.isArray(sp.msg) ? sp.msg[0] : sp.msg ?? "").slice(0, 200);
  const from = (f.page - 1) * f.size;
  const cols = chosenColumns(f.cols);
  const extra = columnSelect(cols);

  const [listRes, kwRes, groupsRes, catRes, myListsRes, cgRes, subRes, admin] = await Promise.all([
    order(realPeopleCount(applyFilters(supabase.from("businesses").select(selectFor(f) + (extra ? `, ${extra}` : ""), { count: "exact" }), f)), f)
      .range(from, from + f.size - 1),
    supabase.from("keyword_summary").select("keyword_id, keyword, google_rows, overture_rows")
      .or("google_rows.gt.0,overture_rows.gt.0").order("keyword").limit(500),
    supabase.rpc("engine_location_groups"),
    f.cat ? supabase.from("category_items").select("id, name, group_id").eq("id", f.cat).maybeSingle()
          : Promise.resolve({ data: null, error: null }),
    supabase.from("my_lists").select("id, name, items").eq("kind", "companies").order("updated_at", { ascending: false }),
    supabase.from("category_groups").select("id, name").order("sort"),                      // YOUR Business Categories
    f.grp ? supabase.from("category_items").select("id, name").eq("group_id", f.grp).order("sort").limit(1000)
          : Promise.resolve({ data: null, error: null }),
    isAdmin(supabase),
  ]);
  const catGroups = (cgRes.data ?? []) as { id: string; name: string }[];
  const subs = (subRes.data ?? []) as { id: string; name: string }[];
  const grpName = catGroups.find((g) => g.id === f.grp)?.name ?? f.grp;
  const myLists = (myListsRes.data ?? []) as { id: number; name: string; items: number }[];
  const current = f.list ? myLists.find((l) => String(l.id) === f.list) ?? { id: Number(f.list), name: `list #${f.list}`, items: 0 } : null;
  const rows = (listRes.data ?? []) as unknown as Row[];
  // Email format(s) per company: email_formats is keyed by domain (no FK), and a domain may have more than one format
  if (cols.some((c) => c.key === "format") && rows.length) {
    const fmtRes = await supabase.from("email_formats").select("domain, pattern, verified").eq("active", true)
      .in("domain", [...new Set(rows.map((r) => r.domain).filter(Boolean))]).limit(5000);
    const byDomain = new Map<string, { pattern: string; verified: boolean }[]>();
    for (const x of (fmtRes.data ?? []) as { domain: string; pattern: string; verified: boolean }[]) {
      byDomain.set(x.domain, [...(byDomain.get(x.domain) ?? []), { pattern: x.pattern, verified: !!x.verified }]);
    }
    for (const r of rows) (r as unknown as { _formats?: unknown; domain: string | null })._formats = byDomain.get(r.domain ?? "") ?? [];
  }
  const total: number = listRes.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / f.size));
  const keywords = (kwRes.data ?? []) as { keyword_id: number; keyword: string; google_rows: number; overture_rows: number }[];
  const groups = (groupsRes.data ?? []) as { country: string; state: string; locations: number }[];
  const countries = [...new Set(groups.map((g) => g.country))].sort();
  const states = groups.filter((g) => !f.country || g.country === f.country).map((g) => g.state).sort();
  const errors = [listRes.error?.message, kwRes.error?.message, groupsRes.error?.message, cgRes.error?.message].filter(Boolean);
  const kwName = keywords.find((k) => String(k.keyword_id) === f.kw)?.keyword ?? (f.kw ? `#${f.kw}` : "");
  const catName = (catRes.data as { name?: string } | null)?.name ?? f.cat;

  // active filters as removable chips
  const chips: { label: string; off: Partial<CompanyFilters> }[] = [];
  if (current) chips.push({ label: `List: ${current.name}`, off: { list: "" } });
  if (f.q) chips.push({ label: `“${f.q}”`, off: { q: "" } });
  if (f.kw) chips.push({ label: `Keyword: ${kwName}`, off: { kw: "" } });
  if (f.grp) chips.push({ label: `Business Category: ${grpName}`, off: { grp: "", cat: "" } });
  if (f.cat) chips.push({ label: `Subcategory: ${catName}`, off: { cat: "" } });
  if (f.country) chips.push({ label: f.country, off: { country: "", state: "" } });
  if (f.state) chips.push({ label: f.state, off: { state: "" } });
  if (f.suburb) chips.push({ label: `Suburb: ${f.suburb}`, off: { suburb: "" } });
  if (f.source) chips.push({ label: `Source: ${f.source}`, off: { source: "" } });
  for (const [k, l] of [["email", "Has email"], ["phone", "Has phone"], ["website", "Has website"], ["people", "Has people"], ["social", "Has social"]] as const)
    if (f[k]) chips.push({ label: l, off: { [k]: false } });
  if (f.rating) chips.push({ label: `Rating ≥ ${f.rating}`, off: { rating: 0 } });
  if (f.enrich) chips.push({ label: `Website visit: ${f.enrich}`, off: { enrich: "" } });
  if (f.es) chips.push({ label: `Email check: ${EMAIL_FILTERS[f.es as EmailFilter]}`, off: { es: "" } });
  if (f.bm) chips.push({ label: `Business match: ${MATCH_FILTERS[f.bm as MatchFilter]}`, off: { bm: "" } });

  const box = "mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm font-normal normal-case tracking-normal text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
  const lbl = "block text-[11px] font-bold uppercase tracking-wider text-slate-500";
  const check = (name: keyof CompanyFilters, label: string) => (
    <label className="flex cursor-pointer items-center gap-2 text-sm text-slate-700">
      <input type="checkbox" name={name} value="1" defaultChecked={Boolean(f[name])} className="h-4 w-4 rounded border-slate-300 accent-indigo-600" />
      {label}
    </label>
  );

  // ---------------- filter panel (plain GET form: filters live in the URL) ----------------
  const panel = (
    <form method="get" action="/companies" className="space-y-4 p-4">
      <input type="hidden" name="f" value="1" />
      <input type="hidden" name="sort" value={f.sort} />
      <input type="hidden" name="size" value={f.size} />
      {f.cols && <input type="hidden" name="cols" value={f.cols} />}
      {f.list && <input type="hidden" name="list" value={f.list} />}
      <div className="flex justify-end">
        <Link href="/companies" className="text-xs font-medium text-indigo-600 hover:underline">Clear all filters</Link>
      </div>
      <label className={lbl}>Search
        <input name="q" defaultValue={f.q} placeholder="Name or domain…" className={box} />
      </label>
      <label className={lbl}>Keyword
        <select name="kw" defaultValue={f.kw} className={box}>
          <option value="">Any</option>
          {f.kw && !keywords.some((k) => String(k.keyword_id) === f.kw) && <option value={f.kw}>{kwName}</option>}
          {keywords.map((k) => <option key={k.keyword_id} value={k.keyword_id}>{k.keyword} ({(k.google_rows + k.overture_rows).toLocaleString()})</option>)}
        </select>
      </label>
      <label className={lbl}>Business Category
        <select name="grp" defaultValue={f.grp} className={box}>
          <option value="">Any</option>
          {catGroups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
        </select>
      </label>
      {f.grp ? (
        <label className={lbl}>Subcategory
          <select name="cat" defaultValue={f.cat} className={box}>
            <option value="">Any in {grpName}</option>
            {f.cat && !subs.some((s) => s.id === f.cat) && <option value={f.cat}>{catName} ({f.cat})</option>}
            {subs.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
      ) : (
        <label className={lbl}>Subcategory ID
          <input name="cat" defaultValue={f.cat} placeholder="e.g. G0001 (or pick a Business Category first)" className={box} />
          {f.cat && <span className="mt-1 block text-[11px] font-normal normal-case tracking-normal text-slate-500">{catName}</span>}
        </label>
      )}
      <div className="grid grid-cols-2 gap-2">
        <label className={lbl}>Country
          <select name="country" defaultValue={f.country} className={box}>
            <option value="">Any</option>
            {countries.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className={lbl}>State
          <select name="state" defaultValue={f.state} className={box}>
            <option value="">Any</option>
            {states.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
      </div>
      <label className={lbl}>Suburb
        <input name="suburb" defaultValue={f.suburb} placeholder="Starts with…" className={box} />
      </label>
      <label className={lbl}>Source
        <select name="source" defaultValue={f.source} className={box}>
          <option value="">Any</option>
          {SOURCES.map((s) => <option key={s} value={s}>{s === "both" ? "Google + Overture" : s[0].toUpperCase() + s.slice(1)}</option>)}
        </select>
      </label>
      <div className="space-y-2">
        <div className={lbl}>Has</div>
        {check("email", "Email")}
        {check("phone", "Phone")}
        {check("website", "Website")}
        {check("people", "People")}
        {check("social", "Social profile")}
      </div>
      <label className={lbl}>Email check
        <select name="es" defaultValue={f.es} className={box}>
          <option value="">Any</option>
          {(Object.keys(EMAIL_FILTERS) as EmailFilter[]).map((k) => <option key={k} value={k}>{EMAIL_FILTERS[k]}</option>)}
        </select>
      </label>
      <label className={lbl}>Business match
        <select name="bm" defaultValue={f.bm} className={box} title="does the company's best email fit the company (its domain, its name, a person from its site)">
          <option value="">Any</option>
          {(Object.keys(MATCH_FILTERS) as MatchFilter[]).map((k) => <option key={k} value={k}>{MATCH_FILTERS[k]}</option>)}
        </select>
      </label>
      <label className={lbl}>Google rating
        <select name="rating" defaultValue={f.rating ? String(f.rating) : ""} className={box}>
          <option value="">Any</option>
          {[4.5, 4, 3.5, 3].map((r) => <option key={r} value={r}>★ {r}+</option>)}
        </select>
      </label>
      <label className={lbl}>Website visit
        <select name="enrich" defaultValue={f.enrich} className={box}>
          <option value="">Any</option>
          {ENRICH.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
        </select>
      </label>
      {check("bl", "Business-like only")}
      <button className="sticky bottom-3 w-full rounded-lg bg-indigo-600 py-2 text-sm font-semibold text-white shadow-md hover:bg-indigo-700">Apply filters</button>
    </form>
  );

  // ---------------- header: title, count, export, sort ----------------
  const header = (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-baseline gap-3">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Companies</h1>
        <span className="text-sm text-slate-500"><b className="font-semibold text-slate-900">{total.toLocaleString()}</b> found</span>
      </div>
      <div className="flex items-center gap-2">
        <div className="flex items-center rounded-lg border border-slate-200 bg-white p-0.5 text-sm shadow-sm">
          {(Object.keys(SORTS) as (keyof typeof SORTS)[]).map((s) => (
            <Link key={s} href={companiesHref(f, { sort: s, page: 1 })}
                  className={`rounded-md px-2.5 py-1 transition ${f.sort === s ? "bg-slate-900 font-semibold text-white" : "text-slate-600 hover:bg-slate-100"}`}>
              {SORTS[s]}
            </Link>
          ))}
        </div>
        <Suspense>
          <ColumnPicker all={COLUMNS.map(({ key, label, group }) => ({ key, label, group }))}
                        chosen={cols.map((c) => c.key)} defaults={DEFAULT_COLS} />
        </Suspense>
        <a href={companiesHref(f, { page: 1 }).replace("/companies?", "/companies/export?")}
           title={total > 10000 ? "only the first 10,000 rows are exported" : "download these companies as CSV"}
           className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">
          Export CSV{total > 10000 ? " (10,000)" : ""}
        </a>
      </div>
    </div>
  );

  const th = "sticky top-0 z-30 whitespace-nowrap border-b border-slate-200 bg-slate-50 px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-500";

  return (
    <FilterShell panel={panel} header={header} active={chips.length} storageKey="companies.filters.open">
      {chips.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {chips.map((c) => (
            <Link key={c.label} href={companiesHref(f, { ...c.off, page: 1 })}
                  className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700 transition hover:bg-indigo-100">
              {c.label} ✕
            </Link>
          ))}
        </div>
      )}

      {errors.length > 0 && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {errors.join(" | ")}</div>}
      {msg && <div className={`rounded-lg px-3 py-2 text-sm ${msg.startsWith("Could not") ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-800"}`}>{msg}</div>}

      <ListBar kind="companies" lists={myLists} total={total} back={companiesHref(f)}
               query={companiesHref(f, { page: 1 }).split("?")[1] ?? ""} current={current}
               addAction={addToList} removeAction={removeFromList} validateAction={admin ? validateCompanies : undefined} />

      {/* the table scrolls inside this box: header row sticks to the top, Company column sticks to the left,
          and the left / right scrollbar is always visible under the rows (no page-wide sideways scrolling) */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="max-h-[calc(100vh-13rem)] overflow-auto [scrollbar-color:#a5b4fc_#f1f5f9] [scrollbar-width:auto]">
        <table className="table-fixed border-separate border-spacing-0 text-sm" style={{ width: Math.max(900, 300 + cols.reduce((a, c) => a + c.width, 0)) }}>
          <colgroup>
            <col style={{ width: 300 }} />
            {cols.map((c) => <col key={c.key} style={{ width: c.width }} />)}
          </colgroup>
          <thead>
            <tr>
              <th className={`${th} left-0 !z-40 border-r shadow-[4px_0_6px_-4px_rgba(15,23,42,0.15)]`}>
                <span className="flex items-center gap-3"><SelectAll /> Company</span>
              </th>
              {cols.map((c) => <th key={c.key} className={th}>{c.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const site = safeUrl(r.website_url);
              return (
                <tr key={r.id} className="group relative">
                  <td className="sticky left-0 z-20 border-b border-r border-slate-200 bg-white px-3 py-3 shadow-[4px_0_6px_-4px_rgba(15,23,42,0.15)] group-hover:bg-indigo-50">
                    <div className="flex min-w-0 items-center gap-3">
                      <RowCheck id={r.id} label={r.name || "company"} />
                      <Avatar name={r.name || "?"} />
                      <div className="min-w-0">
                        <Link href={`/companies/${r.id}`} title={r.name}
                              className="block truncate font-semibold text-slate-900 after:absolute after:inset-0 hover:text-indigo-700">
                          {r.name || "(no name)"}
                        </Link>
                        <div className="flex min-w-0 items-center gap-1.5 text-xs">
                          {site ? <a href={site} target="_blank" rel="noopener noreferrer" className="relative z-10 truncate text-indigo-600 hover:underline">{r.domain || site.replace(/^https?:\/\//, "")}</a>
                                : <span className="text-slate-400">No website</span>}
                        </div>
                      </div>
                    </div>
                  </td>
                  {cols.map((c) => (
                    <td key={c.key} className="border-b border-slate-100 px-3 py-3 align-middle group-hover:bg-indigo-50/60">
                      <div className="min-w-0 w-fit max-w-full">{c.cell(r as unknown as Record<string, unknown>)}</div>
                    </td>
                  ))}
                </tr>
              );
            })}
            {rows.length === 0 && !errors.length && (
              <tr><td colSpan={cols.length + 1} className="px-4 py-14 text-center text-slate-500">
                No company matches these filters. <Link href="/companies" className="font-medium text-indigo-600 underline">Clear all filters</Link>
              </td></tr>
            )}
          </tbody>
        </table>
        </div>

        {/* ---------------- footer: rows per page + pages ---------------- */}
        {total > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/60 px-4 py-2.5 text-sm">
            <div className="flex items-center gap-2 text-slate-500">
              <span>Rows per page</span>
              <span className="flex rounded-lg border border-slate-200 bg-white p-0.5">
                {PAGE_SIZES.map((n) => (
                  <Link key={n} href={companiesHref(f, { size: n, page: 1 })}
                        className={`rounded-md px-2 py-0.5 ${f.size === n ? "bg-slate-900 font-semibold text-white" : "text-slate-600 hover:bg-slate-100"}`}>{n}</Link>
                ))}
              </span>
              <span className="ml-2"><b className="font-semibold text-slate-800">{(from + 1).toLocaleString()}–{Math.min(from + f.size, total).toLocaleString()}</b> of {total.toLocaleString()}</span>
            </div>
            <nav className="flex items-center gap-1">
              <Link href={companiesHref(f, { page: Math.max(1, f.page - 1) })} aria-disabled={f.page <= 1}
                    className={`rounded-md px-2.5 py-1 ${f.page <= 1 ? "pointer-events-none text-slate-300" : "text-slate-700 hover:bg-white"}`}>‹ Prev</Link>
              {pageList(f.page, pages).map((p, i) => p === "…"
                ? <span key={`e${i}`} className="px-1 text-slate-400">…</span>
                : <Link key={p} href={companiesHref(f, { page: p })}
                        className={`min-w-8 rounded-md px-2 py-1 text-center tabular-nums ${p === f.page ? "bg-indigo-600 font-semibold text-white" : "text-slate-700 hover:bg-white"}`}>{p.toLocaleString()}</Link>)}
              <Link href={companiesHref(f, { page: Math.min(pages, f.page + 1) })} aria-disabled={f.page >= pages}
                    className={`rounded-md px-2.5 py-1 ${f.page >= pages ? "pointer-events-none text-slate-300" : "text-slate-700 hover:bg-white"}`}>Next ›</Link>
            </nav>
          </div>
        )}
      </div>
    </FilterShell>
  );
}
