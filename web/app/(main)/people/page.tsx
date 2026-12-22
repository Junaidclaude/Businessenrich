import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { safeUrl } from "@/lib/companies";
import { PEOPLE_PAGE, ROLE_CHIPS, SENIORITY, SENIORITY_STYLE, parsePeopleFilters, peopleFilters, peopleHref, peopleSelect, type PersonRow } from "@/lib/people";
import { Avatar } from "@/components/companies/Bits";
import FilterShell from "@/components/companies/FilterShell";
import ListBar, { RowCheck, SelectAll } from "@/components/lists/ListBar";
import { addToList, removeFromList } from "@/app/(main)/lists/actions";

export const dynamic = "force-dynamic";

// [header, width px]: the table scrolls sideways when these don't fit
const COLS: [string, number][] = [
  ["Person", 270], ["First name", 120], ["Last name", 130], ["Title", 230], ["Seniority", 110],
  ["Found as (page text)", 240], ["Company", 220], ["Person email", 220], ["Company email", 210],
  ["Company phone", 140], ["Website", 180], ["Location", 170], ["Evidence", 130], ["LinkedIn", 100],
  ["Source", 130], ["Found", 100], ["Last seen", 100],
];
const day = (v: string | null) => (v ? new Date(v).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : "—");

export default async function People({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env and login
  const sp = await searchParams;
  const f = parsePeopleFilters(sp);
  const msg = (Array.isArray(sp.msg) ? sp.msg[0] : sp.msg ?? "").slice(0, 200);
  const from = (f.page - 1) * PEOPLE_PAGE;

  const [listRes, kwRes, groupsRes, myListsRes] = await Promise.all([
    peopleFilters(supabase.from("people").select(peopleSelect(f), { count: "exact" }), f).range(from, from + PEOPLE_PAGE - 1),
    supabase.from("keyword_summary").select("keyword_id, keyword, google_rows").gt("google_rows", 0).order("keyword").limit(500),
    supabase.rpc("engine_location_groups"),
    supabase.from("my_lists").select("id, name, items").eq("kind", "people").order("updated_at", { ascending: false }),
  ]);
  const myLists = (myListsRes.data ?? []) as { id: number; name: string; items: number }[];
  const current = f.list ? myLists.find((l) => String(l.id) === f.list) ?? { id: Number(f.list), name: `list #${f.list}`, items: 0 } : null;
  const rows = (listRes.data ?? []) as unknown as PersonRow[];
  const total: number = listRes.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / PEOPLE_PAGE));
  const keywords = (kwRes.data ?? []) as { keyword_id: number; keyword: string }[];
  const groups = (groupsRes.data ?? []) as { country: string; state: string }[];
  const countries = [...new Set(groups.map((g) => g.country))].sort();
  const states = groups.filter((g) => !f.country || g.country === f.country).map((g) => g.state).sort();
  const errors = [listRes.error?.message, kwRes.error?.message, groupsRes.error?.message].filter(Boolean);
  const box = "rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
  const lbl = "text-[11px] font-semibold uppercase tracking-wide text-slate-500";

  const kwName = keywords.find((k) => String(k.keyword_id) === f.kw)?.keyword ?? (f.kw ? `#${f.kw}` : "");
  const chips: { label: string; off: Partial<typeof f> }[] = [];
  if (current) chips.push({ label: `List: ${current.name}`, off: { list: "" } });
  if (f.q) chips.push({ label: `“${f.q}”`, off: { q: "" } });
  if (f.role) chips.push({ label: `Role: ${f.role}`, off: { role: "" } });
  if (f.kw) chips.push({ label: `Keyword: ${kwName}`, off: { kw: "" } });
  if (f.country) chips.push({ label: f.country, off: { country: "", state: "" } });
  if (f.state) chips.push({ label: f.state, off: { state: "" } });
  if (f.email) chips.push({ label: "Has email", off: { email: false } });
  if (f.linkedin) chips.push({ label: "Has LinkedIn", off: { linkedin: false } });
  for (const k of f.sen) chips.push({ label: `Seniority: ${SENIORITY[k as keyof typeof SENIORITY] ?? k}`, off: { sen: f.sen.filter((x) => x !== k) } });
  if (f.all) chips.push({ label: "Including hidden entries", off: { all: false } });
  const field = `${box} mt-1 block w-full font-normal normal-case tracking-normal`;
  const lblB = `${lbl} block`;

  // filter panel (opens as a slide-over, same as Companies)
  const panel = (
    <form method="get" action="/people" className="space-y-4 p-4">
      {f.list && <input type="hidden" name="list" value={f.list} />}
      <div className="flex justify-end"><Link href="/people" className="text-xs font-medium text-indigo-600 hover:underline">Clear all filters</Link></div>
      <label className={lblB}>Search<input name="q" defaultValue={f.q} placeholder="name or role…" className={field} /></label>
      <label className={lblB}>Role word<input name="role" defaultValue={f.role} placeholder="e.g. director" className={field} /></label>
      <div className="flex flex-wrap gap-1.5">
        {ROLE_CHIPS.map((r) => (
          <Link key={r} href={peopleHref(f, { role: f.role === r ? "" : r, page: 1 })}
                className={`rounded-full border px-2.5 py-0.5 text-xs ${f.role === r ? "border-indigo-300 bg-indigo-50 text-indigo-700" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
            {r}{f.role === r ? " ✕" : ""}
          </Link>
        ))}
      </div>
      <label className={lblB}>Company keyword
        <select name="kw" defaultValue={f.kw} className={field}>
          <option value="">any</option>
          {keywords.map((k) => <option key={k.keyword_id} value={k.keyword_id}>{k.keyword}</option>)}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-2">
        <label className={lblB}>Country
          <select name="country" defaultValue={f.country} className={field}>
            <option value="">any</option>
            {countries.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        </label>
        <label className={lblB}>State
          <select name="state" defaultValue={f.state} className={field}>
            <option value="">any</option>
            {states.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
      </div>
      <fieldset className="space-y-1.5">
        <legend className={`${lblB} mb-1.5`}>Seniority</legend>
        <div className="grid grid-cols-2 gap-x-3 gap-y-1.5">
          {(Object.keys(SENIORITY) as (keyof typeof SENIORITY)[]).map((k) => (
            <label key={k} className="flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" name="sen" value={k} defaultChecked={f.sen.includes(k)} className="h-4 w-4 accent-indigo-600" />
              {SENIORITY[k]}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="space-y-2">
        <span className={lblB}>Has</span>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="email" value="1" defaultChecked={f.email} className="h-4 w-4 accent-indigo-600" /> Email</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="linkedin" value="1" defaultChecked={f.linkedin} className="h-4 w-4 accent-indigo-600" /> LinkedIn</label>
        <label className="flex items-start gap-2 pt-1 text-sm text-slate-600"><input type="checkbox" name="all" value="1" defaultChecked={f.all} className="mt-0.5 h-4 w-4 accent-amber-600" />
          Also show hidden entries: “not a person” (headings the crawler mistook for names) and duplicate copies of the same person</label>
      </div>
      <button className="sticky bottom-3 w-full rounded-lg bg-indigo-600 py-2 text-sm font-semibold text-white shadow-md hover:bg-indigo-700">Apply filters</button>
    </form>
  );

  const header = (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-baseline gap-3">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">People</h1>
        <span className="text-sm text-slate-500"><b className="font-semibold text-slate-900">{total.toLocaleString()}</b> found · names and roles exactly as written on each company’s own website</span>
      </div>
      <a href={peopleHref(f, { page: 1 }, "/people/export")}
         className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">Export CSV</a>
    </div>
  );

  return (
    <FilterShell panel={panel} header={header} active={chips.length}>
      {chips.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {chips.map((c) => (
            <Link key={c.label} href={peopleHref(f, { ...c.off, page: 1 })}
                  className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100">{c.label} ✕</Link>
          ))}
        </div>
      )}
      {msg && <div className={`rounded-lg px-3 py-2 text-sm ${msg.startsWith("Could not") ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-800"}`}>{msg}</div>}
      <ListBar kind="people" lists={myLists} total={total} back={peopleHref(f)}
               query={peopleHref(f, { page: 1 }).split("?")[1] ?? ""} current={current}
               addAction={addToList} removeAction={removeFromList} />

      {errors.length > 0 && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {errors.join(" | ")}</div>}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="max-h-[calc(100vh-17rem)] overflow-auto [scrollbar-color:#a5b4fc_#f1f5f9] [scrollbar-width:auto]">
          <table className="table-fixed border-separate border-spacing-0 text-sm" style={{ width: Math.max(900, COLS.reduce((n, c) => n + c[1], 0)) }}>
            <colgroup>{COLS.map(([h, w]) => <col key={h} style={{ width: w }} />)}</colgroup>
            <thead className="text-left text-[11px] font-bold uppercase tracking-wider text-slate-500">
              <tr>{COLS.map(([h], k) =>
                <th key={h} className={`sticky top-0 whitespace-nowrap border-b border-slate-200 bg-slate-50 px-3 py-2.5 ${k === 0 ? "left-0 z-40 border-r shadow-[4px_0_6px_-4px_rgba(15,23,42,0.15)]" : "z-30"}`}>
                  {k === 0 ? <span className="flex items-center gap-3"><SelectAll /> {h}</span> : h}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((p) => {
                const b = p.businesses;
                const td = "border-b border-slate-100 px-3 py-2.5 align-top";
                return (
                  <tr key={p.id} className="group">
                    <td className={`${td} sticky left-0 z-20 border-r border-r-slate-200 bg-white shadow-[4px_0_6px_-4px_rgba(15,23,42,0.15)] group-hover:bg-indigo-50`}>
                      <div className="flex items-center gap-3">
                        <RowCheck id={p.id} label={p.name} />
                        <Avatar name={p.name} />
                        <div className="min-w-0">
                          <div className="truncate font-semibold text-slate-900" title={p.name}>{p.name}</div>
                          <div className="truncate text-xs text-slate-500" title={p.title}>{p.title || p.role || "—"}</div>
                          {p.duplicate_of && <div className="truncate text-[11px] font-medium text-amber-700">duplicate copy of <Link href={`/people?all=1&q=${encodeURIComponent(p.last_name)}`} className="underline">#{p.duplicate_of}</Link></div>}
                          {!p.is_person && <div className="truncate text-[11px] font-medium text-amber-700" title={p.not_person_reason}>not a person? {p.not_person_reason}</div>}
                        </div>
                      </div>
                    </td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}>
                      {p.prefix && <span className="mr-1 text-xs text-slate-400">{p.prefix}</span>}{p.first_name || <span className="text-slate-300">—</span>}
                    </td>
                    <td className={`${td} font-medium text-slate-800 group-hover:bg-indigo-50/60`}>{p.last_name || <span className="font-normal text-slate-300">—</span>}</td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}><div className="line-clamp-2 text-slate-700" title={p.title}>{p.title || <span className="text-slate-300">—</span>}</div></td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}>
                      <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${SENIORITY_STYLE[p.seniority] ?? SENIORITY_STYLE.unknown}`}>
                        {SENIORITY[p.seniority as keyof typeof SENIORITY] ?? p.seniority}
                      </span>
                    </td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}><div className="line-clamp-2 text-xs text-slate-500" title={p.role_text ?? ""}>{p.role_text || "—"}</div></td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}>
                      {b ? <>
                        <Link href={`/companies/${b.id}`} className="block truncate font-medium text-indigo-700 hover:underline" title={b.name}>{b.name}</Link>
                        <div className="truncate text-xs text-slate-400">{b.google_category || ""}</div>
                      </> : "—"}
                    </td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}>
                      {p.email ? <span className="flex items-center gap-1.5">
                        <a href={`mailto:${p.email}`} className="truncate text-slate-700 hover:text-indigo-700" title={p.email}>{p.email}</a>
                        <span className={`rounded px-1 text-[10px] ${p.email_label === "published" ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>{p.email_label}</span>
                      </span> : <span className="text-slate-300">—</span>}
                    </td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}>{b?.email ? <a href={`mailto:${b.email}`} className="block truncate text-slate-700 hover:text-indigo-700" title={b.email}>{b.email}</a> : <span className="text-slate-300">—</span>}</td>
                    <td className={`${td} whitespace-nowrap text-slate-700 group-hover:bg-indigo-50/60`}>{b?.phone || <span className="text-slate-300">—</span>}</td>
                    <td className={`${td} group-hover:bg-indigo-50/60`}>{b && safeUrl(b.website_url) ? <a href={safeUrl(b.website_url)!} target="_blank" rel="noopener noreferrer" className="block truncate text-indigo-600 hover:underline">{b.domain || b.website_url}</a> : <span className="text-slate-300">—</span>}</td>
                    <td className={`${td} text-slate-700 group-hover:bg-indigo-50/60`}>{b ? <><div className="truncate">{b.suburb || ""}</div><div className="text-xs text-slate-400">{[b.state, b.postcode, b.country].filter(Boolean).join(" · ")}</div></> : ""}</td>
                    <td className={`${td} whitespace-nowrap text-xs group-hover:bg-indigo-50/60`}>
                      {safeUrl(p.evidence_url) ? <a href={safeUrl(p.evidence_url)!} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline" title={p.evidence_url ?? ""}>evidence page ↗</a> : <span className="text-slate-300">—</span>}
                    </td>
                    <td className={`${td} whitespace-nowrap text-xs group-hover:bg-indigo-50/60`}>{safeUrl(p.linkedin_url) ? <a href={safeUrl(p.linkedin_url)!} target="_blank" rel="noopener noreferrer" className="text-[#0a66c2] hover:underline">LinkedIn ↗</a> : <span className="text-slate-300">—</span>}</td>
                    <td className={`${td} whitespace-nowrap text-xs text-slate-500 group-hover:bg-indigo-50/60`}>{p.source} · {p.confidence}</td>
                    <td className={`${td} whitespace-nowrap text-xs text-slate-500 group-hover:bg-indigo-50/60`}>{day(p.found_at)}</td>
                    <td className={`${td} whitespace-nowrap text-xs text-slate-500 group-hover:bg-indigo-50/60`}>{day(p.last_seen_at)}</td>
                  </tr>
                );
              })}
              {rows.length === 0 && !errors.length && (
                <tr><td colSpan={COLS.length} className="px-4 py-14 text-center text-slate-500">
                  No person matches these filters. <Link href="/people" className="text-indigo-600 underline">Clear filters</Link>
                </td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
      <p className="-mt-2 text-xs text-slate-400">Scroll sideways in the table to see all {COLS.length} columns. Person first/last name, seniority and photo are not collected yet.</p>

      {total > 0 && (
        <nav className="flex items-center justify-between text-sm">
          <span className="text-slate-500">{(from + 1).toLocaleString()}–{Math.min(from + PEOPLE_PAGE, total).toLocaleString()} of {total.toLocaleString()}</span>
          <span className="flex gap-1.5">
            {f.page > 1 && <Link href={peopleHref(f, { page: f.page - 1 })} className="rounded-md border border-slate-200 bg-white px-2.5 py-1 shadow-sm">‹ Previous</Link>}
            {f.page < pages && <Link href={peopleHref(f, { page: f.page + 1 })} className="rounded-md border border-slate-200 bg-white px-2.5 py-1 shadow-sm">Next ›</Link>}
          </span>
        </nav>
      )}
    </FilterShell>
  );
}
