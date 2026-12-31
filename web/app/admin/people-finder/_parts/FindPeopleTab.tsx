import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import MultiSelect from "@/components/admin/MultiSelect";
import SubmitButton from "@/components/admin/SubmitButton";
import { PICK_SIZE, applyPick, parsePick, pickHref, pickQuery, pickSelect } from "@/lib/peoplePick";
import { sourceOf } from "@/lib/peopleSources";
import { sizeText } from "@/lib/companySize";
import { startPeopleFind, stopPeopleFind } from "../actions";
import StartBar, { PickAll, PickRow } from "./StartBar";

type SP = Record<string, string | string[] | undefined>;
type Job = {
  id: number; source: string; country: string; label: string; status: string; total: number; done: number; failed: number;
  people_found: number; people_added: number; progress_text: string; error: string; stop_requested: boolean;
  heartbeat_at: string | null; created_at: string; started_at: string | null; finished_at: string | null;
};
type Item = {
  pos: number; status: string; found: number; added: number; detail: string; business_id: number;
  businesses: { name: string; website_url: string | null } | null;
};

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();
const card = "rounded-xl border border-slate-200 bg-white shadow-sm";
const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
const label = "block space-y-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const th = "px-2 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const td = "border-t border-slate-100 px-2 py-1.5 align-top";
const PILL: Record<string, string> = {
  queued: "bg-slate-100 text-slate-700", running: "bg-blue-50 text-blue-700", done: "bg-emerald-50 text-emerald-700",
  stopped: "bg-amber-50 text-amber-800", failed: "bg-rose-50 text-rose-700", pending: "bg-slate-100 text-slate-600",
  skipped: "bg-slate-100 text-slate-500",
};
const when = (s: string | null) =>
  s ? new Date(s).toLocaleString("en-AU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const active = (j: Job) => j.status === "queued" || j.status === "running";

function Pill({ s }: { s: string }) {
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${PILL[s] ?? PILL.queued}`}>{s}</span>;
}

function Bar({ value, total }: { value: number; total: number }) {
  const pct = total ? Math.round((value * 100) / total) : 0;
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100"><div className="h-full bg-indigo-500" style={{ width: `${pct}%` }} /></div>
      <span className="text-[11px] tabular-nums text-slate-500">{value.toLocaleString()} / {total.toLocaleString()}</span>
    </div>
  );
}

function JobDetail({ job, items }: { job: Job; items: Item[] }) {
  const src = sourceOf(job.source);
  const waitingPc = src?.runsOn === "pc" && active(job);
  return (
    <div className={`${card} space-y-3 p-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-semibold text-slate-900">{job.label || src?.label}</div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          {active(job) && <AutoRefresh seconds={5} />}<Pill s={job.status} />{when(job.created_at)}
        </div>
      </div>
      <Bar value={job.done + job.failed} total={job.total} />
      <div className="flex flex-wrap gap-4 text-sm">
        <span><b className="font-semibold text-slate-900">{job.people_found.toLocaleString()}</b> people found</span>
        <span><b className="font-semibold text-slate-900">{job.people_added.toLocaleString()}</b> new</span>
        {job.failed > 0 && <span className="text-rose-700">{job.failed} companies failed</span>}
        {job.people_found > 0 && <Link href={`/admin/people-finder?tab=email&pj=${job.id}&level=dm`} className="text-indigo-700 hover:underline">Find their decision makers&apos; emails →</Link>}
      </div>
      {job.error && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{job.error}</p>}
      {!job.error && job.progress_text && <p className="text-xs text-slate-500">{job.progress_text}</p>}
      {waitingPc && (
        <p className="rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900">
          Waiting for your PC: in the engine folder run <code className="rounded bg-blue-100 px-1">../.venv/Scripts/python.exe people_find.py --linkedin</code>, sign in to LinkedIn in the Chrome window, press Enter.
        </p>
      )}
      {active(job) && !job.stop_requested && (
        <form action={stopPeopleFind}>
          <input type="hidden" name="job" value={job.id} />
          <SubmitButton pendingText="Stopping…" className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50">Stop</SubmitButton>
        </form>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr><th className={th}>#</th><th className={th}>Company</th><th className={th}>Status</th><th className={th}>People</th><th className={th}>What happened</th></tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={i.pos}>
                <td className={`${td} tabular-nums text-slate-400`}>{i.pos}</td>
                <td className={td}>
                  <Link href={`/admin/people-finder?tab=companies&company=${i.business_id}`} className="text-slate-800 hover:text-indigo-700">{i.businesses?.name ?? i.business_id}</Link>
                  {i.businesses?.website_url && <div className="text-[11px] text-slate-400">{i.businesses.website_url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</div>}
                </td>
                <td className={td}><Pill s={i.status} /></td>
                <td className={`${td} tabular-nums`}>{i.status === "pending" ? "" : <>{i.found}{i.added > 0 && <span className="text-emerald-700"> ({i.added} new)</span>}</>}</td>
                <td className={`${td} text-xs text-slate-500`}>{i.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {job.total > items.length && <p className="mt-2 text-xs text-slate-400">First {items.length} of {job.total.toLocaleString()} companies.</p>}
      </div>
    </div>
  );
}

type PickRowT = {
  id: number; name: string; website_url: string | null; suburb: string | null; state: string | null; country: string | null;
  company_size: string | null; linkedin_members: number | null;
  category_items: { name: string } | null; people: { count: number }[]; lp: { url: string }[];
};

export default async function FindPeopleTab({ supabase, sp }: { supabase: SupabaseClient; sp: SP }) {
  const jobId = Number(one(sp.job)) || 0;
  const f = parsePick(sp);
  const from = (f.page - 1) * PICK_SIZE;
  const [groups, lists, places, jobsRes, jobRes, itemRes, pick] = await Promise.all([
    supabase.from("category_groups").select("id, name").order("sort"),
    supabase.from("my_lists").select("id, name").eq("kind", "companies").order("updated_at", { ascending: false }),
    supabase.rpc("engine_location_groups"),
    supabase.from("people_find_jobs").select("*").order("id", { ascending: false }).limit(15),
    jobId ? supabase.from("people_find_jobs").select("*").eq("id", jobId).maybeSingle() : Promise.resolve({ data: null }),
    jobId ? supabase.from("people_find_items").select("pos, status, found, added, detail, business_id, businesses(name, website_url)")
      .eq("job_id", jobId).order("pos").limit(300) : Promise.resolve({ data: [] }),
    applyPick(supabase.from("businesses").select(pickSelect(f, true), { count: "exact" }), f, true)
      .order("name").order("id").range(from, from + PICK_SIZE - 1),
  ]);
  const jobs = (jobsRes.data ?? []) as Job[];
  const job = (jobRes.data ?? null) as Job | null;
  const items = (itemRes.data ?? []) as unknown as Item[];
  const rows = (pick.data ?? []) as unknown as PickRowT[];
  const total = pick.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / PICK_SIZE));
  // the countries and states we hold
  const loc = ((places.data ?? []) as { country: string; state: string; locations: number }[]).filter((r) => r.country);
  const countries = [...new Set(loc.map((r) => r.country))].sort();
  const states = [...new Map(loc.filter((r) => r.state && (!f.cty.length || f.cty.includes(r.country)))
    .sort((a, b) => b.locations - a.locations).map((r) => [r.state, { value: r.state, label: r.state, note: r.country }])).values()];

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
      <form action="/admin/people-finder" className={`${card} space-y-3 p-4`}>
        <input type="hidden" name="tab" value="find" />
        <input type="hidden" name="f" value="1" />
        <h2 className="text-sm font-semibold text-slate-900">Which companies</h2>
        <div className={label}><span>Business Category</span>
          <MultiSelect name="grp" searchable initial={f.grp}
                       options={((groups.data ?? []) as { id: string; name: string }[]).map((g) => ({ value: g.id, label: g.name }))} />
        </div>
        <div className={label}><span>Country</span>
          <MultiSelect name="cty" initial={f.cty}
                       options={countries.map((c) => ({ value: c, label: c }))} />
        </div>
        <div className={label}><span>State / region</span>
          <MultiSelect name="st" searchable initial={f.st} options={states} />
        </div>
        <label className={label}><span>Name contains</span><input name="q" defaultValue={f.q} className={field} placeholder="dental" autoComplete="off" /></label>
        {(lists.data ?? []).length > 0 && (
          <label className={label}><span>From a list</span>
            <select name="list" defaultValue={f.list} className={field}>
              <option value="">Any company</option>
              {(lists.data ?? []).map((l: { id: number; name: string }) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </label>
        )}
        <fieldset className="space-y-1">
          <legend className={`${label} mb-1`}>People</legend>
          {([["none", "No people found yet"], ["has", "Has people"], ["any", "Any"]] as const).map(([v, t]) => (
            <label key={v} className="flex items-center gap-2 text-sm text-slate-700"><input type="radio" name="pp" value={v} defaultChecked={f.pp === v} /> {t}</label>
          ))}
        </fieldset>
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" name="web" value="1" defaultChecked={f.web} /> Has a website</label>
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" name="li" value="1" defaultChecked={f.li} /> LinkedIn company page known</label>
        <div className="flex items-center gap-2">
          <button className="flex-1 rounded-lg bg-slate-800 px-3 py-2 text-sm font-semibold text-white hover:bg-slate-900">Show companies</button>
          <Link href="/admin/people-finder?tab=find" className="px-2 text-sm text-slate-500 hover:text-slate-800">Reset</Link>
        </div>
      </form>

      <div className="min-w-0 space-y-4">
        {job && <JobDetail job={job} items={items} />}
        <StartBar action={startPeopleFind} query={pickQuery(f)} total={total} initialSource={job?.source} />
        <div className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
            <h2 className="text-sm font-semibold text-slate-900"><b>{total.toLocaleString()}</b> <span className="font-normal text-slate-600">compan{total === 1 ? "y matches" : "ies match"}</span></h2>
            {pages > 1 && (
              <div className="flex items-center gap-3 text-xs">
                {f.page > 1 && <Link href={pickHref(f, { page: f.page - 1 })} className="text-indigo-700 hover:underline">← Previous</Link>}
                <span className="text-slate-500">Page {f.page} of {pages.toLocaleString()}</span>
                {f.page < pages && <Link href={pickHref(f, { page: f.page + 1 })} className="text-indigo-700 hover:underline">Next →</Link>}
              </div>
            )}
          </div>
          {pick.error && <p className="mx-4 mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{pick.error.message}</p>}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr>
                <th className={`${th} w-8 pl-4`}><PickAll key={`${f.page}-${total}`} /></th><th className={th}>Company</th><th className={th}>Location</th>
                <th className={th}>Category</th><th className={th}>Size</th><th className={th}>LinkedIn</th><th className={th}>People</th>
              </tr></thead>
              <tbody>
                {rows.map((r) => {
                  const n = r.people?.[0]?.count ?? 0;
                  return (
                    <tr key={r.id} className="hover:bg-slate-50/60">
                      <td className={`${td} pl-4`}><PickRow id={r.id} label={r.name} /></td>
                      <td className={td}>
                        <Link href={`/companies/${r.id}`} className="text-slate-800 hover:text-indigo-700">{r.name}</Link>
                        {r.website_url && <div className="text-[11px] text-slate-400">{r.website_url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</div>}
                      </td>
                      <td className={`${td} text-xs text-slate-500`}>{[r.suburb, r.state, r.country].filter(Boolean).join(", ")}</td>
                      <td className={`${td} text-xs text-slate-500`}>{r.category_items?.name ?? "—"}</td>
                      <td className={`${td} text-xs text-slate-500`}>{sizeText(r) || "—"}</td>
                      <td className={`${td} text-xs`}>{r.lp?.[0] ? <a href={r.lp[0].url} target="_blank" rel="noreferrer" className="text-indigo-700 hover:underline">page</a> : <span className="text-slate-300">—</span>}</td>
                      <td className={`${td} tabular-nums`}>
                        {n ? <Link href={`/admin/people-finder?tab=companies&company=${r.id}`} className="text-indigo-700 hover:underline">{n}</Link> : <span className="text-xs text-slate-400">none yet</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!rows.length && !pick.error && <p className="px-4 py-3 text-sm text-slate-500">No company matches these filters.</p>}
          </div>
        </div>

        <div className={`${card} p-4`}>
          <h2 className="mb-2 text-sm font-semibold text-slate-900">Searches</h2>
          {jobs.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : (
            <table className="w-full text-sm">
              <thead><tr><th className={th}>Search</th><th className={th}>Status</th><th className={th}>Companies</th><th className={th}>People</th><th className={th}>Started</th></tr></thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id} className={j.id === jobId ? "bg-indigo-50/50" : ""}>
                    <td className={td}><Link href={`/admin/people-finder?job=${j.id}`} className="text-slate-800 hover:text-indigo-700">{j.label || sourceOf(j.source)?.label}</Link></td>
                    <td className={td}><Pill s={j.status} /></td>
                    <td className={`${td} w-48`}><Bar value={j.done + j.failed} total={j.total} /></td>
                    <td className={`${td} tabular-nums`}>{j.people_found}{j.people_added > 0 && <span className="text-emerald-700"> ({j.people_added} new)</span>}</td>
                    <td className={`${td} text-xs text-slate-500`}>{when(j.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
