import { Fragment } from "react";
import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import FormatField from "@/components/admin/FormatField";
import MultiSelect from "@/components/admin/MultiSelect";
import { makeLocal } from "@/lib/emailFinder";
import { EMAIL_MAX_CHOICES, formatPeople, LEVELS, RECENT_DAYS, RESULT, ruleText, type Cand } from "@/lib/peopleEmail";
import {
  EMAIL_FILTERS, EMAIL_PICK_SIZE, applyCompanies, applyPeople, companiesSelect, emailPickHref, emailPickQuery, parseEmailPick,
  peopleSelect,
} from "@/lib/peopleEmailPick";
import { findFormatEmails, findPeopleEmails, setFormatActive, teachFormat } from "../actions";
import { combosOf, readFindSettings, readPacing } from "@/lib/findSettings";
import { verdictOf } from "@/lib/confidence";
import ComboStats from "./ComboStats";
import Evidence, { ConfidenceBadge, type Smtp } from "./Evidence";
import EmailStartBar from "./EmailStartBar";
import { PickAll, PickRow } from "./StartBar";

// People finder > Find email: the best email of your companies' people. Which people: a list of people (or their
// companies) with filters (lib/peopleEmailPick.ts), ticked or all at once. Each person is an Email finder search on
// the company's domain (no email is sent); only what is needed is asked at the mail server (lib/peopleEmail.ts).
// engine/people_find.py --serve saves the best address on the person when the check is done.

type SP = Record<string, string | string[] | undefined>;
type Batch = { id: number; label: string; needed_only: boolean; total: number; created_at: string };
type Find = {
  id: number; pos: number; person_id: number; job_id: number | null; domain: string; rule: string; asked: number;
  total: number; cands: Cand[]; status: string; result: string; best_email: string; best_score: number; detail: string;
  done_at: string | null;
  people: { name: string; title: string; seniority: string; business_id: number; businesses: { name: string } | null } | null;
};
type VJob = { id: number; status: string; step: string | null; pairs_done: number; pairs_total: number };
type Format = { id?: number; domain: string; pattern: string; mail_domain: string; verified?: boolean; active?: boolean };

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

function Answer({ f, job }: { f: Find; job?: VJob }) {
  const pill = (text: string, tone: string) => <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${tone}`}>{text}</span>;
  if (f.status === "checking") {
    if (!job) return pill("saving the best guess", "bg-blue-50 text-blue-700");
    if (job.status === "queued" && job.step?.startsWith("waiting:")) return pill("paced", "bg-amber-50 text-amber-800");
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

function BatchDetail({ batch, finds, jobs, items }: { batch: Batch; finds: Find[]; jobs: Map<number, VJob>; items: Map<number, Map<string, Smtp>> }) {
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
              const its = f.job_id ? items.get(f.job_id) : undefined;
              return (
                <Fragment key={f.id}>
                <tr>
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
                    {f.job_id && jobs.get(f.job_id)?.status === "queued" && jobs.get(f.job_id)?.step?.startsWith("waiting:") && (
                      <div className="mt-1 text-[11px] text-amber-800">{jobs.get(f.job_id)?.step?.replace(/^waiting:\s*/, "")}</div>
                    )}
                    {(f.status === "done" || f.status === "checking") && f.detail && <div className="mt-1 text-[11px] text-slate-500">{f.detail}</div>}
                  </td>
                  <td className={td}>
                    {f.best_email
                      ? <span className="flex flex-wrap items-center gap-1.5 font-mono text-xs">{f.best_email}<ConfidenceBadge verdict={verdictOf(f.result, f.best_score)} /></span>
                      : f.status === "done" ? <ConfidenceBadge verdict={verdictOf(f.result, f.best_score)} /> : <span className="text-xs text-slate-400">—</span>}
                    {f.job_id && <Link href={`/admin/emails?tab=find&job=${f.job_id}`} className="block text-[11px] text-indigo-700 hover:underline">every address →</Link>}
                  </td>
                </tr>
                {f.cands?.length > 0 && (
                  <tr>
                    <td />
                    <td colSpan={4} className="pb-3 pr-2">
                      <details className="group">
                        <summary className="cursor-pointer select-none text-[11px] font-medium text-indigo-700 hover:underline">
                          Why these scores — every address ({f.cands.length}){f.done_at ? ` · searched ${when(f.done_at)}` : ""}
                        </summary>
                        <div className="mt-2"><Evidence cands={f.cands} items={its ?? new Map<string, Smtp>()} best={f.best_email} status={f.result} score={f.best_score} done={f.status === "done"} /></div>
                      </details>
                    </td>
                  </tr>
                )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

type PersonRow = {
  id: number; name: string; title: string; seniority: string; email: string | null; email_status: string;
  email_score: number | null; email_checked_at: string | null; business_id: number;
  b: { name: string; website_url: string | null; suburb: string | null; state: string | null; country: string | null } | null;
};
type CompanyRow = {
  id: number; name: string; website_url: string | null; suburb: string | null; state: string | null; country: string | null;
  m: { count: number }[]; ap: { count: number }[]; wp: { count: number }[];
};
const site = (u: string | null | undefined) => (u ?? "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
const level = (s: string) => (s && s !== "unknown" ? s.replace("_", "-") : "");

/** Company email formats: teach a company's format (from an address you know there, or written), mark it verified,
 *  and find the emails of its people without one (lib/peopleEmail.ts: the format and the ones next to it are asked). */
function Formats({ formats, counts, failed, query }: { formats: Format[]; counts: Map<string, number>; failed: boolean; query: string }) {
  const byDomain = new Map<string, Format[]>();
  for (const t of formats) byDomain.set(t.domain, [...(byDomain.get(t.domain) ?? []), t]);
  return (
    <section className={card}>
      <form action={teachFormat} className="grid items-start gap-2 border-b border-slate-100 p-4 md:grid-cols-[1fr_1.6fr_1fr_1fr_auto_auto]">
        <input type="hidden" name="query" value={query} />
        <h2 className="text-sm font-semibold text-slate-900 md:col-span-6">Company email formats</h2>
        <label className={label}><span>Company website</span><input name="site" className={field} placeholder="shop.com.au" autoComplete="off" /></label>
        <div className={label}><span>An address you know there, or the format</span><FormatField className={field} /></div>
        <label className={label}><span>First name</span><input name="first" className={field} placeholder="Jane" autoComplete="off" /></label>
        <label className={label}><span>Last name</span><input name="last" className={field} placeholder="Smith" autoComplete="off" /></label>
        <label className="flex items-center gap-2 text-sm text-slate-700 md:mt-7"><input type="checkbox" name="verified" value="1" /> Verified</label>
        <button className="rounded-lg bg-slate-800 md:mt-6 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-900">Save</button>
      </form>
      {failed ? (
        <p className="px-4 py-3 text-sm text-amber-800">Run engine/sql/people_find_4.sql first.</p>
      ) : formats.length > 0 && (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <th className="px-4 py-2">Company</th><th className="px-2 py-2">Formats</th>
              <th className="px-2 py-2">Without email</th><th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {[...byDomain.entries()].map(([domain, list]) => {
              const n = counts.get(domain) ?? 0;
              const anyOn = list.some((t) => t.active !== false);
              return (
                <tr key={domain}>
                  <td className="px-4 py-2 align-top">{domain}</td>
                  <td className="px-2 py-2">
                    <div className="space-y-1">
                      {list.map((t) => {
                        const on = t.active !== false;
                        return (
                          <div key={t.id ?? t.pattern} className={`flex flex-wrap items-center gap-2 ${on ? "" : "text-slate-400"}`}>
                            <span className="font-mono">{t.pattern}</span>
                            <span className="text-xs text-slate-500">{makeLocal(t.pattern, "jane", "smith")}@{t.mail_domain || t.domain}</span>
                            {t.verified
                              ? <span className="rounded-md bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">verified</span>
                              : <span className="rounded bg-slate-100 px-1 text-[10px] font-semibold text-slate-500">learned</span>}
                            <form action={setFormatActive} className="inline">
                              <input type="hidden" name="query" value={query} />
                              <input type="hidden" name="id" value={t.id ?? ""} />
                              <input type="hidden" name="domain" value={t.domain} />
                              <input type="hidden" name="active" value={on ? "0" : "1"} />
                              <button className="text-[11px] text-slate-500 hover:text-slate-800">{on ? "turn off" : "turn on"}</button>
                            </form>
                          </div>
                        );
                      })}
                    </div>
                  </td>
                  <td className="px-2 py-2 align-top tabular-nums">{n.toLocaleString()}</td>
                  <td className="px-4 py-2 align-top">
                    {anyOn && n > 0 && (
                      <form action={findFormatEmails} className="flex items-center gap-2">
                        <input type="hidden" name="query" value={query} />
                        <input type="hidden" name="domain" value={domain} />
                        <select name="max" defaultValue="5" className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-xs">
                          {EMAIL_MAX_CHOICES.map((m) => <option key={m} value={m}>{m} people</option>)}
                        </select>
                        <button className="rounded-md bg-indigo-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-indigo-700">Find emails</button>
                      </form>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default async function FindEmailTab({ supabase, sp }: { supabase: SupabaseClient; sp: SP }) {
  const batchId = Number(one(sp.eb)) || 0;
  const f = parseEmailPick(sp);
  const from = (f.page - 1) * EMAIL_PICK_SIZE;
  const list = f.view === "people"
    ? applyPeople(supabase.from("people").select(peopleSelect(f, true), { count: "exact" }), f)
      .order("business_id").order("id").range(from, from + EMAIL_PICK_SIZE - 1)
    : applyCompanies(supabase.from("businesses").select(companiesSelect(f), { count: "exact" }), f)
      .order("name").order("id").range(from, from + EMAIL_PICK_SIZE - 1);
  const [jobsRes, batchesRes, batchRes, findsRes, groups, places, pick, busyRes, formatsRes, settingsRes, paceRes] = await Promise.all([
    supabase.from("people_find_jobs").select("id, label, people_found").gt("people_found", 0).order("id", { ascending: false }).limit(20),
    supabase.from("people_email_batches").select("*").order("id", { ascending: false }).limit(15),
    batchId ? supabase.from("people_email_batches").select("*").eq("id", batchId).maybeSingle() : Promise.resolve({ data: null, error: null }),
    batchId ? supabase.from("people_email_finds")
      .select("id, pos, person_id, job_id, domain, rule, asked, total, cands, status, result, best_email, best_score, detail, done_at, people(name, title, seniority, business_id, businesses(name))")
      .eq("batch_id", batchId).order("pos").limit(100) : Promise.resolve({ data: [], error: null }),
    supabase.from("category_groups").select("id, name").order("sort"),
    supabase.rpc("engine_location_groups"),
    list,
    supabase.from("people_email_finds").select("person_id").eq("status", "checking").limit(2000),
    supabase.from("email_formats").select("*").order("updated_at", { ascending: false }).limit(20),
    readFindSettings(supabase),
    readPacing(supabase),
  ]);
  const formats = (formatsRes.data ?? []) as Format[];
  const settingsMissing = [settingsRes.missing && "people_find_8.sql", paceRes.missing && "people_find_7.sql"].filter(Boolean);
  // people of each company without an address (or with only an unanswered guess)
  const without = new Map(await Promise.all([...new Set(formats.map((t) => t.domain))].map(async (d): Promise<[string, number]> => {
    const { sel } = await formatPeople(supabase, d).catch(() => ({ sel: null }));
    const r = sel ? await sel.limit(2000) : null;
    return [d, r?.data?.length ?? 0];
  })));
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
  const findJobIds = [...new Set(finds.filter((f) => f.job_id).map((f) => f.job_id as number))];
  const [vjobs, allFinds, itemsRes] = await Promise.all([
    jobIds.length ? supabase.from("email_verify_jobs").select("id, status, step, pairs_done, pairs_total").in("id", jobIds) : Promise.resolve({ data: [] }),
    batches.length ? supabase.from("people_email_finds").select("batch_id, status, result").in("batch_id", batches.map((b) => b.id)).limit(2000) : Promise.resolve({ data: [] }),
    // the mail server's answer per asked address (the evidence shown under each person); keyed by job -> email
    findJobIds.length ? supabase.from("email_verify_items").select("job_id, email, email_raw, status, smtp_result, reasons")
      .in("job_id", findJobIds).not("checked_at", "is", null).limit(4000) : Promise.resolve({ data: [] }),
  ]);
  const jobs = new Map(((vjobs.data ?? []) as VJob[]).map((j) => [j.id, j]));
  const itemsByJob = new Map<number, Map<string, Smtp>>();
  for (const it of (itemsRes.data ?? []) as { job_id: number; email: string | null; email_raw: string | null; status: string | null; smtp_result: string | null; reasons: string[] | null }[]) {
    const e = (it.email || it.email_raw || "").toLowerCase();
    if (!e) continue;
    const m = itemsByJob.get(it.job_id) ?? new Map<string, Smtp>();
    m.set(e, { status: it.status ?? "", smtp_result: it.smtp_result ?? "", reasons: it.reasons ?? [] });
    itemsByJob.set(it.job_id, m);
  }
  const byBatch = new Map<number, { status: string; result: string }[]>();
  for (const f of (allFinds.data ?? []) as { batch_id: number; status: string; result: string }[]) {
    byBatch.set(f.batch_id, [...(byBatch.get(f.batch_id) ?? []), f]);
  }
  const busy = new Set(((busyRes.data ?? []) as { person_id: number }[]).map((r) => r.person_id));
  const total = pick.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / EMAIL_PICK_SIZE));
  const people = f.view === "people" ? (pick.data ?? []) as unknown as PersonRow[] : [];
  const companies = f.view === "companies" ? (pick.data ?? []) as unknown as CompanyRow[] : [];
  const countries = [...new Set(((places.data ?? []) as { country: string }[]).map((r) => r.country).filter(Boolean))].sort();
  const noun = f.view === "people" ? (total === 1 ? "person matches" : "people match") : (total === 1 ? "company matches" : "companies match");

  return (
    <div className="space-y-4">
    <Formats formats={formats} counts={without} failed={!!formatsRes.error} query={emailPickQuery(f)} />
    <div className="grid items-start gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
      <form action="/admin/people-finder" className={`${card} space-y-3 p-4`}>
        <input type="hidden" name="tab" value="email" />
        <input type="hidden" name="f" value="1" />
        <h2 className="text-sm font-semibold text-slate-900">Which people</h2>
        <fieldset className="space-y-1">
          <legend className={`${label} mb-1`}>Show</legend>
          <div className="flex gap-4">
            {([["people", "People"], ["companies", "Companies"]] as const).map(([v, t]) => (
              <label key={v} className="flex items-center gap-2 text-sm text-slate-700"><input type="radio" name="view" value={v} defaultChecked={f.view === v} /> {t}</label>
            ))}
          </div>
        </fieldset>
        <fieldset className="space-y-1">
          <legend className={`${label} mb-1`}>Email</legend>
          {EMAIL_FILTERS.map((e) => (
            <label key={e.key} className="flex items-center gap-2 text-sm text-slate-700"><input type="radio" name="em" value={e.key} defaultChecked={f.em === e.key} /> {e.label}</label>
          ))}
        </fieldset>
        <label className={label}><span>Level</span>
          <select name="level" defaultValue={f.level} className={field}>{LEVELS.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}</select>
        </label>
        <label className={label}><span>Company name contains</span><input name="q" className={field} placeholder="dental" autoComplete="off" defaultValue={f.q} /></label>
        <div className={label}><span>Country</span>
          <MultiSelect name="cty" initial={f.cty} options={countries.map((c) => ({ value: c, label: c }))} />
        </div>
        <div className={label}><span>Business Category</span>
          <MultiSelect name="grp" searchable initial={f.grp}
                       options={((groups.data ?? []) as { id: string; name: string }[]).map((g) => ({ value: g.id, label: g.name }))} />
        </div>
        {searches.length > 0 && (
          <label className={label}><span>From a people search</span>
            <select name="pj" className={field} defaultValue={f.pj ? String(f.pj) : ""}>
              <option value="">Any</option>
              {searches.map((s) => <option key={s.id} value={s.id}>#{s.id} {s.label} ({s.people_found})</option>)}
            </select>
          </label>
        )}
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" name="recent" value="1" defaultChecked={f.recent} /> Leave out people searched in the last {RECENT_DAYS} days</label>
        <div className="flex items-center gap-2">
          <button className="flex-1 rounded-lg bg-slate-800 px-3 py-2 text-sm font-semibold text-white hover:bg-slate-900">Show {f.view}</button>
          <Link href="/admin/people-finder?tab=email" className="px-2 text-sm text-slate-500 hover:text-slate-800">Reset</Link>
        </div>
      </form>


      <div className="min-w-0 space-y-4">
        {batch && <BatchDetail batch={batch} finds={finds} jobs={jobs} items={itemsByJob} />}
        <EmailStartBar action={findPeopleEmails} query={emailPickQuery(f)} total={total} view={f.view}
                       saved={formats.filter((t) => t.active !== false).map((t) => ({ pattern: t.pattern, domain: t.domain, verified: !!t.verified }))}
                       settings={settingsRes.s} paces={paceRes.rows}
                       missing={settingsMissing.length ? `Run engine/sql/${settingsMissing.join(" and ")} first.` : ""} />
        <ComboStats supabase={supabase} combos={combosOf(settingsRes.s)} live={busy.size > 0} />
        <div className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
            <h2 className="text-sm font-semibold text-slate-900"><b>{total.toLocaleString()}</b> <span className="font-normal text-slate-600">{noun}</span></h2>
            {pages > 1 && (
              <div className="flex items-center gap-3 text-xs">
                {f.page > 1 && <Link href={emailPickHref(f, { page: f.page - 1 })} className="text-indigo-700 hover:underline">← Previous</Link>}
                <span className="text-slate-500">Page {f.page} of {pages.toLocaleString()}</span>
                {f.page < pages && <Link href={emailPickHref(f, { page: f.page + 1 })} className="text-indigo-700 hover:underline">Next →</Link>}
              </div>
            )}
          </div>
          {pick.error && <p className="mx-4 mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{pick.error.message}</p>}
          <div className="overflow-x-auto">
            {f.view === "people" ? (
              <table className="w-full text-sm">
                <thead><tr>
                  <th className={`${th} w-8 pl-4`}><PickAll what="person" key={`p-${f.page}-${total}`} /></th><th className={th}>Person</th>
                  <th className={th}>Company</th><th className={th}>Email</th><th className={th}>Last searched</th>
                </tr></thead>
                <tbody>
                  {people.map((p) => (
                    <tr key={p.id} className="hover:bg-slate-50/60">
                      <td className={`${td} pl-4`}><PickRow id={p.id} label={p.name} /></td>
                      <td className={td}>
                        <div className="text-slate-800">{p.name}</div>
                        <div className="text-[11px] text-slate-500">{[p.title, level(p.seniority) !== p.title?.toLowerCase() && level(p.seniority)].filter(Boolean).join(" · ")}</div>
                      </td>
                      <td className={td}>
                        <Link href={`/admin/people-finder?tab=companies&company=${p.business_id}`} className="text-slate-800 hover:text-indigo-700">{p.b?.name ?? p.business_id}</Link>
                        <div className="text-[11px] text-slate-400">{[site(p.b?.website_url), p.b?.country].filter(Boolean).join(" · ")}</div>
                      </td>
                      <td className={`${td} whitespace-nowrap`}>
                        {busy.has(p.id) ? <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700">searching now</span>
                          : p.email ? (
                            <span className="flex flex-wrap items-center gap-1.5 font-mono text-xs">{p.email}
                              <ConfidenceBadge verdict={verdictOf(p.email_status, p.email_score ?? 0)} />
                            </span>
                          ) : p.email_status === "not_found" ? <ConfidenceBadge verdict={verdictOf("not_found", 0)} />
                          : <span className="text-xs text-slate-400">none yet</span>}
                      </td>
                      <td className={`${td} whitespace-nowrap text-xs text-slate-500`}>{when(p.email_checked_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <table className="w-full text-sm">
                <thead><tr>
                  <th className={`${th} w-8 pl-4`}><PickAll what="company" key={`c-${f.page}-${total}`} /></th><th className={th}>Company</th>
                  <th className={th}>Location</th><th className={th}>People</th><th className={th}>With email</th><th className={th}>Match</th>
                </tr></thead>
                <tbody>
                  {companies.map((c) => (
                    <tr key={c.id} className="hover:bg-slate-50/60">
                      <td className={`${td} pl-4`}><PickRow id={c.id} label={c.name} /></td>
                      <td className={td}>
                        <Link href={`/companies/${c.id}`} className="text-slate-800 hover:text-indigo-700">{c.name}</Link>
                        {c.website_url && <div className="text-[11px] text-slate-400">{site(c.website_url)}</div>}
                      </td>
                      <td className={`${td} text-xs text-slate-500`}>{[c.suburb, c.state, c.country].filter(Boolean).join(", ")}</td>
                      <td className={`${td} tabular-nums`}><Link href={`/admin/people-finder?tab=companies&company=${c.id}`} className="text-indigo-700 hover:underline">{c.ap?.[0]?.count ?? 0}</Link></td>
                      <td className={`${td} tabular-nums ${(c.wp?.[0]?.count ?? 0) > 0 ? "text-emerald-700" : "text-slate-400"}`}>{c.wp?.[0]?.count ?? 0}</td>
                      <td className={`${td} tabular-nums font-semibold text-slate-800`}>{c.m?.[0]?.count ?? 0}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {total === 0 && !pick.error && <p className="px-4 py-3 text-sm text-slate-500">Nothing matches these filters.</p>}
          </div>
        </div>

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
    </div>
  );
}
