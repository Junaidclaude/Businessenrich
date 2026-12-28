import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import BulkVerifyForm from "@/components/admin/BulkVerifyForm";
import SubmitButton from "@/components/admin/SubmitButton";
import {
  ITEM_SELECT, JOB_SELECT, OLD_STATUSES, REASON_TONE, STATUS_TEXT, TONE_STYLE, mailboxTested, mainReason, reasonText, type VerifyItem, type VerifyJob,
} from "@/lib/emailCheck";
import { stepStates } from "@/lib/emailSteps";
import { stopVerifyJob, verifyList, verifyOne } from "../actions";
import { CheckList, MatchCell, MatchTable, ScoreCell, ScoreTable, StepDots, StepDotsHead, Stepper } from "./steps";
import {
  Bar, JobPill, OfflineNote, Pager, ReasonChip, STATUS_BAR, StackBar, StatusBadge, btnGhost, btnPrimary, card, input, label, n, one, td, th, when,
} from "./ui";

type SP = Record<string, string | string[] | undefined>;
const PAGE = 50;
// rules v6 statuses, then those of older rules (likely_good, deliverable_unverified, valid): do not contact, older
// rules and pending are shown only when a list still has some
const ITEM_STATUSES = ["verified", "unverified", "risky", "invalid", "unknown", "suppressed", "likely_good", "deliverable_unverified", "valid", "pending"] as const;
const ALWAYS = ["verified", "unverified", "risky", "invalid", "unknown"];
const active = (j: VerifyJob | null | undefined) => !!j && (j.status === "queued" || j.status === "running");
const href = (job: number, change: Record<string, string | number> = {}) => {
  const p = new URLSearchParams({ tab: "verify" });
  if (job) p.set("job", String(job));
  for (const [k, v] of Object.entries(change)) if (v !== "" && v !== 1) p.set(k, String(v));
  return "/admin/emails?" + p.toString();
};

/** what an email job / companies job found, from its counts */
function jobCounts(j: VerifyJob) {
  const c = j.counts ?? {};
  const g = (k: string) => Number(c[k] ?? 0);
  const old = OLD_STATUSES.reduce((a, k) => a + g(k), 0);     // checked with older rules
  const parts = [...["verified", "unverified", "risky", "invalid", "suppressed", "unknown"].map((k) => ({ key: k, value: g(k) })), { key: "old", value: old }];
  return { parts, total: parts.reduce((a, x) => a + x.value, 0), get: (k: string) => (k === "old" ? old : g(k)) };
}

function ResultCard({ item, job }: { item: VerifyItem | null; job: VerifyJob }) {
  if (!item || active(job)) {
    return (
      <div className="flex items-center gap-3 rounded-lg border border-blue-100 bg-blue-50/50 p-4 text-sm text-blue-900">
        <span className="h-5 w-5 shrink-0 animate-spin rounded-full border-2 border-blue-400 border-t-transparent" aria-hidden="true" />
        <div className="min-w-0">
          <div className="truncate font-semibold">Checking {item?.email_raw ?? job.label}…</div>
          <div className="text-xs text-blue-800/80">{job.status === "queued" ? "Waiting for the email checker on your PC" : job.step || "Looking up the mail server"}</div>
          <div className="mt-2"><Stepper run={job} compact /></div>
        </div>
      </div>
    );
  }
  if (job.status === "failed") {
    return <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">The check failed: {job.error || "unknown problem"}</div>;
  }
  if (item.status === "pending") {      // the job ended (stopped) before this email was reached: no answer, not "checking"
    return <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
      Not checked: the check {job.status === "stopped" ? "was stopped" : "ended"} before {item.email_raw} was reached. Verify it again.
    </div>;
  }
  const business = !!(item.company || item.website);
  const main = mainReason(item.reasons, item.status, business);
  const others = item.reasons.filter((r) => r !== main && r !== "fixed_format");
  const meter = STATUS_BAR[item.status] ?? "bg-slate-400";
  return (
    <div className="space-y-3 rounded-lg border border-slate-200 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate text-base font-semibold text-slate-900" title={item.email || item.email_raw}>{item.email || item.email_raw}</div>
          {item.email && item.email !== item.email_raw.trim().toLowerCase() && <div className="truncate text-xs text-slate-400">as typed: {item.email_raw}</div>}
        </div>
        <div className="shrink-0 text-right">
          <StatusBadge s={item.status} big tested={mailboxTested(item.reasons)} />
          <div className="mt-1 text-xs text-slate-500">score <b className="text-slate-900"><ScoreCell score={item.score} reasons={item.reasons} status={item.status} /></b>/100</div>
          {business && item.business_match && <div className="mt-1"><MatchCell match={item.business_match} score={item.match_score} reasons={item.reasons} /></div>}
        </div>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100" role="img" aria-label={`score ${item.score} of 100`}>
        <div className={`h-full rounded-full ${meter}`} style={{ width: `${item.score}%` }} />
      </div>
      {main && <p className={`rounded-md px-2.5 py-1.5 text-sm ${TONE_STYLE[REASON_TONE[main] ?? "info"]}`}>{reasonText(main)}</p>}
      {item.suggestion && (
        <form action={verifyOne} className="flex flex-wrap items-center gap-2 rounded-md bg-amber-50 px-2.5 py-1.5 text-sm text-amber-900">
          Did you mean <b>{item.suggestion}</b>?
          <input type="hidden" name="email" value={item.suggestion} />
          <SubmitButton className="rounded border border-amber-300 bg-white px-2 py-0.5 text-xs font-semibold hover:bg-amber-100" pendingText="…">Check it</SubmitButton>
        </form>
      )}
      <div className="rounded-md border border-slate-100 bg-slate-50/50 p-3">
        <CheckList states={stepStates(item.reasons, business)} reasons={item.reasons}
                   info={{ domain: item.domain, mx: item.mx_provider, suggestion: item.suggestion }} />
      </div>
      <div className="rounded-md border border-slate-100 p-3">
        <ScoreTable reasons={item.reasons} status={item.status} score={item.score} />
      </div>
      {business && item.business_match && (
        <div className="rounded-md border border-slate-100 p-3">
          <MatchTable reasons={item.reasons} match={item.business_match} score={item.match_score} />
        </div>
      )}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <div><dt className={label}>Type</dt><dd className="text-slate-800">{[item.kind === "role" ? "Role address" : item.kind === "personal" ? "Personal" : "General", item.is_free ? "free email" : ""].filter(Boolean).join(" · ") || "—"}</dd></div>
        <div><dt className={label}>In your database</dt><dd className="truncate text-slate-800" title={item.in_db_note}>{item.in_db ? `${n(item.in_db)}× · ${item.in_db_note}` : "not found"}</dd></div>
      </dl>
      {others.length > 0 && (
        <div className="flex flex-wrap gap-1">{others.map((r) => <ReasonChip key={r} code={r} />)}</div>
      )}
      <p className="text-[11px] text-slate-400">Checked {when(item.checked_at)}.{OLD_STATUSES.includes(item.status) ? " Older rules: check it again." : ""}</p>
    </div>
  );
}

export default async function VerifyTab({ supabase, sp, online }: { supabase: SupabaseClient; sp: SP; online: boolean }) {
  const jobId = Number.parseInt(one(sp.job), 10) || 0;
  const ist = (ITEM_STATUSES as readonly string[]).includes(one(sp.ist)) ? one(sp.ist) : "";
  const page = Math.max(1, Math.min(1000, Number.parseInt(one(sp.ipage) || "1", 10) || 1));

  const [jobsRes, selRes] = await Promise.all([
    supabase.from("email_verify_jobs").select(JOB_SELECT).order("id", { ascending: false }).limit(12),
    jobId ? supabase.from("email_verify_jobs").select(JOB_SELECT).eq("id", jobId).maybeSingle() : Promise.resolve({ data: null, error: null }),
  ]);
  const jobs = (jobsRes.data ?? []) as unknown as VerifyJob[];
  const sel = (selRes.data ?? null) as unknown as VerifyJob | null;
  const single = sel && sel.kind === "emails" && sel.pairs_total === 1 ? sel : null;
  const list = sel && sel.kind === "emails" && sel.pairs_total > 1 ? sel : null;

  // the selected single email / list
  let item: VerifyItem | null = null;
  let items: VerifyItem[] = [], itemTotal = 0;
  const counts: Record<string, number> = {};
  if (single) {
    const { data } = await supabase.from("email_verify_items").select(ITEM_SELECT).eq("job_id", single.id).order("pos").limit(1).maybeSingle();
    item = (data ?? null) as unknown as VerifyItem | null;
  }
  if (list) {
    let q = supabase.from("email_verify_items").select(ITEM_SELECT, { count: "exact" }).eq("job_id", list.id);
    if (ist) q = q.eq("status", ist);
    const [itemsRes, ...countRes] = await Promise.all([
      q.order("pos").range((page - 1) * PAGE, page * PAGE - 1),
      ...ITEM_STATUSES.map((s) => supabase.from("email_verify_items").select("id", { count: "exact", head: true }).eq("job_id", list.id).eq("status", s)),
    ]);
    items = (itemsRes.data ?? []) as unknown as VerifyItem[];
    itemTotal = itemsRes.count ?? 0;
    ITEM_STATUSES.forEach((s, i) => { counts[s] = countRes[i].count ?? 0; });
  }
  // single emails in the recent list: their own status and score
  const singleIds = jobs.filter((j) => j.kind === "emails" && j.pairs_total === 1 && j.status === "done").map((j) => j.id);
  const singleOf = new Map<number, VerifyItem>();
  if (singleIds.length) {
    const { data } = await supabase.from("email_verify_items").select(ITEM_SELECT + ", job_id").in("job_id", singleIds);
    for (const x of (data ?? []) as unknown as (VerifyItem & { job_id: number })[]) singleOf.set(x.job_id, x);
  }
  const anyActive = jobs.some(active) || active(sel);
  const err = [jobsRes.error?.message, selRes.error?.message].filter(Boolean);

  return (
    <div className="space-y-4">
      {anyActive && <div className="flex justify-end"><AutoRefresh seconds={active(single) ? 2 : 4} /></div>}
      {!online && anyActive && <OfflineNote />}
      {err.length > 0 && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{err.join(" · ")}</div>}

      <div className="grid gap-4 lg:grid-cols-5">
        {/* ---------------- one email ---------------- */}
        <section className={`${card} p-4 lg:col-span-2`}>
          <h2 className="text-sm font-semibold text-slate-900">Verify an email</h2>
          <p className="mt-0.5 text-xs text-slate-500">Is the address real and will mail arrive? Answer in a few seconds.</p>
          <form action={verifyOne} className="mt-3 space-y-2">
            <div className="flex gap-2">
              <input name="email" type="text" inputMode="email" autoComplete="off" required maxLength={320}
                     defaultValue={single ? item?.email_raw ?? single.label : ""} placeholder="name@company.com" className={input} />
              <SubmitButton className={btnPrimary} pendingText="…">Verify</SubmitButton>
            </div>
            <details className="group text-xs text-slate-500">
              <summary className="cursor-pointer select-none hover:text-slate-700">+ Company and website (optional: also checks the email belongs to it)</summary>
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                <input name="company" maxLength={200} placeholder="Company name" className={input} />
                <input name="website" maxLength={300} placeholder="company.com.au" className={input} />
              </div>
            </details>
          </form>
          {single && <div className="mt-4"><ResultCard item={item} job={single} /></div>}
        </section>

        {/* ---------------- a list ---------------- */}
        <section className={`${card} p-4 lg:col-span-3`}>
          <h2 className="text-sm font-semibold text-slate-900">Bulk verify</h2>
          <p className="mb-3 mt-0.5 text-xs text-slate-500">Paste a list or upload a CSV. You can download the results as CSV.</p>
          <BulkVerifyForm action={verifyList} />
        </section>
      </div>

      {/* ---------------- the selected list ---------------- */}
      {list && (
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h2 className="truncate text-sm font-semibold text-slate-900">{list.label}</h2>
                <JobPill s={list.status} />
              </div>
              <div className="text-xs text-slate-500">#{list.id} · {n(list.pairs_total)} emails · started {when(list.started_at ?? list.created_at)}{list.finished_at ? ` · finished ${when(list.finished_at)}` : ""}</div>
            </div>
            <div className="flex items-center gap-2">
              {active(list) && (
                <form action={stopVerifyJob}>
                  <input type="hidden" name="id" value={list.id} />
                  <input type="hidden" name="back" value={href(list.id)} />
                  <SubmitButton className={`${btnGhost} !py-1.5 text-rose-700`} disabled={list.stop_requested} pendingText="…">{list.stop_requested ? "Stopping…" : list.status === "queued" ? "Cancel" : "Stop"}</SubmitButton>
                </form>
              )}
              <Link href={`/admin/emails?tab=steps&run=j${list.id}`} className={`${btnGhost} !py-1.5`}>Step by step</Link>
              <a href={`/admin/emails/jobs/${list.id}/export`} className={`${btnGhost} !py-1.5`}>⤓ Download CSV</a>
            </div>
          </div>
          {active(list) && (
            <div className="space-y-2 border-b border-slate-100 px-4 py-3">
              <Stepper run={list} />
              <div className="flex justify-between text-xs text-slate-500"><span>{list.step || "waiting"}</span><span className="tabular-nums">{n(list.pairs_done)} / {n(list.pairs_total)} emails</span></div>
              <Bar value={list.pairs_done} total={list.pairs_total} />
            </div>
          )}
          {list.error && <div className="border-b border-slate-100 bg-red-50 px-4 py-2 text-sm text-red-700">{list.error}</div>}
          <div className="flex flex-wrap items-center gap-1 border-b border-slate-100 px-3 py-2 text-sm">
            {[["", "All", list.pairs_total], ...ITEM_STATUSES.filter((s) => ALWAYS.includes(s) || counts[s]).map((s) => [s, STATUS_TEXT[s], counts[s]])].map(([v, l, c]) => (
              <Link key={String(v)} href={href(list.id, { ist: String(v) })}
                    className={`rounded-md px-2.5 py-1 ${ist === v ? "bg-slate-900 font-semibold text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                {l} <span className={`tabular-nums ${ist === v ? "text-slate-300" : "text-slate-400"}`}>{n(Number(c))}</span>
              </Link>
            ))}
            <div className="ml-auto w-40"><StackBar total={list.pairs_total} parts={ITEM_STATUSES.map((s) => ({ key: s, value: counts[s] ?? 0 }))} /></div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-separate border-spacing-0 text-sm">
              <thead><tr>
                {["#", "Email", "Status"].map((h) => <th key={h} className={th}>{h}</th>)}
                <th className={th}><div className="mb-0.5">Steps</div><StepDotsHead /></th>
                {["Score", "Match", "Why", "Company / website", "In your database"].map((h) => <th key={h} className={th}>{h}</th>)}
              </tr></thead>
              <tbody>
                {items.length === 0 && <tr><td colSpan={9} className="px-4 py-10 text-center text-slate-500">Nothing here.</td></tr>}
                {items.map((x) => (
                  <tr key={x.id} className="hover:bg-slate-50/70">
                    <td className={`${td} w-10 text-xs tabular-nums text-slate-400`}>{x.pos}</td>
                    <td className={`${td} max-w-[260px]`}>
                      <div className="truncate font-medium text-slate-800" title={x.email || x.email_raw}>{x.email || x.email_raw}</div>
                      {x.suggestion && <div className="truncate text-xs text-amber-700">did you mean {x.suggestion}?</div>}
                    </td>
                    <td className={td}><StatusBadge s={x.status === "pending" && !active(list) ? "not_checked" : x.status} tested={mailboxTested(x.reasons)} /></td>
                    <td className={td}><StepDots states={stepStates(x.reasons, !!(x.company || x.website), x.status === "pending")} reasons={x.reasons ?? []}
                                                 info={{ domain: x.domain, mx: x.mx_provider, suggestion: x.suggestion }} /></td>
                    <td className={`${td} tabular-nums text-slate-800`}><ScoreCell score={x.score} reasons={x.reasons} pending={x.status === "pending"} status={x.status} /></td>
                    <td className={td}>{x.status === "pending" ? "" : <MatchCell match={x.business_match} score={x.match_score} reasons={x.reasons} />}</td>
                    <td className={`${td} max-w-[280px]`}><ReasonChip code={mainReason(x.reasons, x.status, !!(x.company || x.website))} /></td>
                    <td className={`${td} max-w-[200px] truncate text-xs text-slate-600`} title={[x.company, x.website].filter(Boolean).join(" · ")}>{[x.company, x.website].filter(Boolean).join(" · ") || "—"}</td>
                    <td className={`${td} max-w-[220px] truncate text-xs text-slate-600`} title={x.in_db_note}>{x.in_db ? x.in_db_note : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-xs text-slate-500">
            <span>{n(itemTotal)} emails{ist ? ` (${STATUS_TEXT[ist]})` : ""}</span>
            <Pager page={page} pages={Math.max(1, Math.ceil(itemTotal / PAGE))} href={(p) => href(list.id, { ist, ipage: p })} />
          </div>
        </section>
      )}

      {/* ---------------- recent ---------------- */}
      <section className={card}>
        <div className="border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-slate-900">Recent verifications</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-sm">
            <thead><tr>{["Name", "Started", "Status", "Progress", "Result", ""].map((h, i) => <th key={i} className={th}>{h}</th>)}</tr></thead>
            <tbody>
              {jobs.length === 0 && <tr><td colSpan={6} className="px-4 py-10 text-center text-slate-500">No verification yet: type an email or paste a list above.</td></tr>}
              {jobs.map((j) => {
                const c = jobCounts(j);
                const done = j.status === "done" || j.status === "stopped";
                const kind = j.kind === "companies" ? `Companies · ${n(j.pairs_total)} emails` : j.pairs_total === 1 ? "Single email" : `List · ${n(j.pairs_total)} emails`;
                return (
                  <tr key={j.id} className={`hover:bg-slate-50/70 ${j.id === sel?.id ? "bg-indigo-50/40" : ""}`}>
                    <td className={`${td} max-w-[280px]`}>
                      <div className="truncate font-medium text-slate-800" title={j.label}>{j.label || `#${j.id}`}</div>
                      <div className="text-xs text-slate-500">{kind}</div>
                    </td>
                    <td className={`${td} whitespace-nowrap text-xs text-slate-500`}>{when(j.started_at ?? j.created_at)}</td>
                    <td className={td}><JobPill s={j.status} /></td>
                    <td className={`${td} w-40`}>
                      {active(j) ? <div className="space-y-1"><Bar value={j.pairs_done} total={j.pairs_total || 1} /><div className="text-[11px] tabular-nums text-slate-500">{n(j.pairs_done)} / {n(j.pairs_total)}</div></div>
                        : <span className="text-xs tabular-nums text-slate-500">{n(j.pairs_done)} / {n(j.pairs_total)}</span>}
                    </td>
                    <td className={`${td} w-56`}>
                      {singleOf.has(j.id) ? (() => {
                        const x = singleOf.get(j.id)!;
                        return (
                          <div className="flex items-center gap-2">
                            <StatusBadge s={x.status === "pending" && !active(j) ? "not_checked" : x.status} tested={mailboxTested(x.reasons)} />
                            <span className="text-xs text-slate-500">score <b className="text-slate-900"><ScoreCell score={x.score} reasons={x.reasons} status={x.status} /></b></span>
                          </div>
                        );
                      })() : done && (j.pairs_total > 0) ? (
                        <div className="space-y-1">
                          <StackBar total={c.total} parts={c.parts} />
                          <div className="text-[11px] tabular-nums text-slate-500">
                            ✓ {n(c.get("verified"))} · ✉ {n(c.get("unverified"))} · ! {n(c.get("risky"))} · ✕ {n(c.get("invalid"))}
                            {c.get("unknown") ? ` · ? ${n(c.get("unknown"))} unknown` : ""}{c.get("suppressed") ? ` · ⊘ ${n(c.get("suppressed"))} do not contact` : ""}
                            {c.get("old") ? ` · ${n(c.get("old"))} older rules` : ""}
                          </div>
                        </div>
                      ) : j.error ? <span className="block max-w-56 truncate text-xs text-red-600" title={j.error}>{j.error}</span> : <span className="text-xs text-slate-400">—</span>}
                    </td>
                    <td className={`${td} whitespace-nowrap text-right`}>
                      <Link href={`/admin/emails?tab=steps&run=j${j.id}`} className="mr-3 text-xs font-semibold text-indigo-600 hover:underline">Steps</Link>
                      {j.kind === "emails" && <Link href={href(j.id)} className="text-xs font-semibold text-indigo-600 hover:underline">View</Link>}
                      {j.kind === "emails" && j.pairs_total > 1 && <a href={`/admin/emails/jobs/${j.id}/export`} className="ml-3 text-xs font-semibold text-indigo-600 hover:underline">CSV</a>}
                      {j.kind === "companies" && <Link href="/admin/emails?tab=database" className="text-xs font-semibold text-indigo-600 hover:underline">Database</Link>}
                      {active(j) && (
                        <form action={stopVerifyJob} className="ml-3 inline">
                          <input type="hidden" name="id" value={j.id} />
                          <input type="hidden" name="back" value={href(sel?.id ?? 0)} />
                          <button className="text-xs font-semibold text-rose-600 hover:underline" disabled={j.stop_requested}>{j.status === "queued" ? "Cancel" : "Stop"}</button>
                        </form>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
