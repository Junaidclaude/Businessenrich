import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import SubmitButton from "@/components/admin/SubmitButton";
import { EMAIL_MAX_CHOICES, LEVELS, RECENT_DAYS, RESULT, ruleText, type Cand } from "@/lib/peopleEmail";
import { findPeopleEmails } from "../actions";
import FindCombos from "../../emails/_parts/FindCombos";

// People finder > Find email: the best email of your companies' people. Each person is an Email finder search on
// the company's domain (no email is sent); only what is needed is asked at the mail server (lib/peopleEmail.ts).
// engine/people_find.py --serve saves the best address on the person when the check is done.

type SP = Record<string, string | string[] | undefined>;
type Batch = { id: number; label: string; needed_only: boolean; total: number; created_at: string };
type Find = {
  id: number; pos: number; person_id: number; job_id: number | null; domain: string; rule: string; asked: number;
  total: number; cands: Cand[]; status: string; result: string; best_email: string; best_score: number; detail: string;
  people: { name: string; title: string; seniority: string; business_id: number; businesses: { name: string } | null } | null;
};
type VJob = { id: number; status: string; pairs_done: number; pairs_total: number };

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();
const card = "rounded-xl border border-slate-200 bg-white shadow-sm";
const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
const label = "block space-y-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const head = "border-t border-slate-100 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400";
const th = "px-2 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const td = "border-t border-slate-100 px-2 py-1.5 align-top";
const when = (s: string | null) =>
  s ? new Date(s).toLocaleString("en-AU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const FOUND = ["worked", "verified", "profile"];
const GUESS = ["accept_all", "no_answer"];

function Score({ v }: { v: number }) {
  const tone = v >= 70 ? "bg-emerald-100 text-emerald-800" : v >= 35 ? "bg-amber-100 text-amber-800" : v > 0 ? "bg-slate-100 text-slate-600" : "bg-rose-50 text-rose-700";
  return <span className={`inline-block min-w-[2.25rem] rounded-md px-1.5 py-0.5 text-center text-xs font-semibold tabular-nums ${tone}`}>{v}</span>;
}

function Answer({ f, job }: { f: Find; job?: VJob }) {
  const pill = (text: string, tone: string) => <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${tone}`}>{text}</span>;
  if (f.status === "checking") {
    if (!job) return pill("saving the best guess", "bg-blue-50 text-blue-700");
    return job.status === "queued" ? pill("waiting for the email checker", "bg-slate-100 text-slate-600")
      : pill(`checking ${job.pairs_done}/${job.pairs_total}`, "bg-blue-50 text-blue-700");
  }
  if (f.status === "done") return pill(RESULT[f.result]?.text ?? f.result, RESULT[f.result]?.tone ?? "bg-slate-100 text-slate-600");
  return <>{pill(f.status, f.status === "failed" ? "bg-rose-50 text-rose-700" : "bg-slate-100 text-slate-500")}</>;
}

function counts(finds: Pick<Find, "status" | "result">[]) {
  return {
    found: finds.filter((f) => f.status === "done" && FOUND.includes(f.result)).length,
    guess: finds.filter((f) => f.status === "done" && GUESS.includes(f.result)).length,
    none: finds.filter((f) => f.status === "done" && f.result === "not_found").length,
    waiting: finds.filter((f) => f.status === "checking").length,
    other: finds.filter((f) => f.status === "skipped" || f.status === "failed").length,
  };
}

function BatchDetail({ batch, finds, jobs }: { batch: Batch; finds: Find[]; jobs: Map<number, VJob> }) {
  const c = counts(finds);
  return (
    <div className={`${card} space-y-3 p-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-semibold text-slate-900">{batch.label}</div>
        <div className="flex items-center gap-2 text-xs text-slate-500">{c.waiting > 0 && <AutoRefresh seconds={10} />}{when(batch.created_at)}</div>
      </div>
      <div className="flex flex-wrap gap-4 text-sm">
        <span><b className="font-semibold text-emerald-700">{c.found}</b> found</span>
        <span><b className="font-semibold text-amber-700">{c.guess}</b> best guess</span>
        <span><b className="font-semibold text-slate-900">{c.none}</b> not found</span>
        {c.waiting > 0 && <span><b className="font-semibold text-blue-700">{c.waiting}</b> waiting</span>}
        {c.other > 0 && <span className="text-slate-500">{c.other} skipped / failed</span>}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr><th className={th}>#</th><th className={th}>Person</th><th className={th}>Asked at the mail server</th><th className={th}>Answer</th><th className={th}>Best email</th></tr></thead>
          <tbody>
            {finds.map((f) => {
              const p = f.people;
              return (
                <tr key={f.id}>
                  <td className={`${td} tabular-nums text-slate-400`}>{f.pos}</td>
                  <td className={td}>
                    <div className="text-slate-800">{p?.name ?? f.person_id}</div>
                    <div className="text-[11px] text-slate-500">{[p?.title, p?.seniority && p.seniority !== "unknown" && p.seniority !== p.title?.toLowerCase() ? p.seniority.replace("_", "-") : ""].filter(Boolean).join(" · ")}</div>
                    {p && <Link href={`/admin/people-finder?tab=companies&company=${p.business_id}`} className="text-[11px] text-indigo-700 hover:underline">{p.businesses?.name ?? f.domain}</Link>}
                  </td>
                  <td className={`${td} text-xs text-slate-500`}>
                    {f.status === "skipped" || f.status === "failed" ? f.detail : ruleText(f.rule, f.asked, f.total)}
                  </td>
                  <td className={td}>
                    <Answer f={f} job={f.job_id ? jobs.get(f.job_id) : undefined} />
                    {f.status === "done" && f.detail && <div className="mt-1 text-[11px] text-slate-500">{f.detail}</div>}
                  </td>
                  <td className={td}>
                    {f.best_email ? <span className="flex items-center gap-1.5 font-mono text-xs">{f.best_email}<Score v={f.best_score} /></span> : <span className="text-xs text-slate-400">—</span>}
                    {f.job_id && <Link href={`/admin/emails?tab=find&job=${f.job_id}`} className="text-[11px] text-indigo-700 hover:underline">every address →</Link>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default async function FindEmailTab({ supabase, sp }: { supabase: SupabaseClient; sp: SP }) {
  const batchId = Number(one(sp.eb)) || 0;
  const [jobsRes, batchesRes, batchRes, findsRes] = await Promise.all([
    supabase.from("people_find_jobs").select("id, label, people_found").gt("people_found", 0).order("id", { ascending: false }).limit(20),
    supabase.from("people_email_batches").select("*").order("id", { ascending: false }).limit(15),
    batchId ? supabase.from("people_email_batches").select("*").eq("id", batchId).maybeSingle() : Promise.resolve({ data: null, error: null }),
    batchId ? supabase.from("people_email_finds")
      .select("id, pos, person_id, job_id, domain, rule, asked, total, cands, status, result, best_email, best_score, detail, people(name, title, seniority, business_id, businesses(name))")
      .eq("batch_id", batchId).order("pos").limit(100) : Promise.resolve({ data: [], error: null }),
  ]);
  if (batchesRes.error && /does not exist|schema cache|could not find/i.test(batchesRes.error.message)) {
    return (
      <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        The tables for Find email are not there yet. Run <code className="rounded bg-amber-100 px-1">python engine/run_sql.py engine/sql/people_find_2.sql --apply</code>, then reload.
      </div>
    );
  }
  const searches = (jobsRes.data ?? []) as { id: number; label: string; people_found: number }[];
  const batches = (batchesRes.data ?? []) as Batch[];
  const batch = (batchRes.data ?? null) as Batch | null;
  const finds = (findsRes.data ?? []) as unknown as Find[];
  const jobIds = finds.filter((f) => f.status === "checking" && f.job_id).map((f) => f.job_id as number);
  const [vjobs, allFinds] = await Promise.all([
    jobIds.length ? supabase.from("email_verify_jobs").select("id, status, pairs_done, pairs_total").in("id", jobIds) : Promise.resolve({ data: [] }),
    batches.length ? supabase.from("people_email_finds").select("batch_id, status, result").in("batch_id", batches.map((b) => b.id)).limit(2000) : Promise.resolve({ data: [] }),
  ]);
  const jobs = new Map(((vjobs.data ?? []) as VJob[]).map((j) => [j.id, j]));
  const byBatch = new Map<number, { status: string; result: string }[]>();
  for (const f of (allFinds.data ?? []) as { batch_id: number; status: string; result: string }[]) {
    byBatch.set(f.batch_id, [...(byBatch.get(f.batch_id) ?? []), f]);
  }

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
      <form action={findPeopleEmails} className={`${card} space-y-3 p-4`}>
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Find email</h2>
          <p className="text-xs text-slate-500">The best email of each person, from the company&apos;s domain. No email is sent.</p>
        </div>
        <div className={head}>Which people</div>
        {searches.length > 0 && (
          <label className={label}><span>From a people search</span>
            <select name="job" className={field} defaultValue={one(sp.pj)}>
              <option value="">Any</option>
              {searches.map((s) => <option key={s.id} value={s.id}>#{s.id} {s.label} ({s.people_found})</option>)}
            </select>
          </label>
        )}
        <label className={label}><span>Company name contains</span><input name="q" className={field} placeholder="dental" autoComplete="off" defaultValue={one(sp.q).slice(0, 80)} /></label>
        <label className={label}><span>Level</span>
          <select name="level" className={field}>{LEVELS.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}</select>
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" name="noemail" value="1" defaultChecked /> Only people without an email</label>
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" name="recent" value="1" defaultChecked /> Skip people searched in the last {RECENT_DAYS} days</label>
        <label className={label}><span>At most</span>
          <select name="max" defaultValue="5" className={field}>{EMAIL_MAX_CHOICES.map((m) => <option key={m} value={m}>{m} {m === 1 ? "person" : "people"}</option>)}</select>
        </label>
        <div className={head}>How</div>
        <FindCombos />
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input type="checkbox" name="needed" value="1" defaultChecked className="mt-1" />
          <span>Ask the mail server only what is needed<span className="block text-[11px] text-slate-500">The 3 most likely when the domain&apos;s pattern is known, only the address with a public profile, none on an accept-all domain.</span></span>
        </label>
        <SubmitButton className="w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-700" pendingText="Reading websites and public profiles…">Find emails</SubmitButton>
      </form>

      <div className="space-y-4">
        {batch && <BatchDetail batch={batch} finds={finds} jobs={jobs} />}
        <div className={`${card} p-4`}>
          <h2 className="mb-2 text-sm font-semibold text-slate-900">Email searches</h2>
          {batches.length === 0 ? <p className="text-sm text-slate-500">None yet.</p> : (
            <table className="w-full text-sm">
              <thead><tr><th className={th}>Search</th><th className={th}>Found</th><th className={th}>Best guess</th><th className={th}>Not found</th><th className={th}>Waiting</th><th className={th}>Started</th></tr></thead>
              <tbody>
                {batches.map((b) => {
                  const c = counts(byBatch.get(b.id) ?? []);
                  return (
                    <tr key={b.id} className={b.id === batchId ? "bg-indigo-50/50" : ""}>
                      <td className={td}><Link href={`/admin/people-finder?tab=email&eb=${b.id}`} className="text-slate-800 hover:text-indigo-700">{b.label}</Link></td>
                      <td className={`${td} tabular-nums text-emerald-700`}>{c.found}</td>
                      <td className={`${td} tabular-nums text-amber-700`}>{c.guess}</td>
                      <td className={`${td} tabular-nums`}>{c.none}</td>
                      <td className={`${td} tabular-nums text-blue-700`}>{c.waiting || ""}</td>
                      <td className={`${td} text-xs text-slate-500`}>{when(b.created_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
