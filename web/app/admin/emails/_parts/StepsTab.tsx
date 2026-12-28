import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import SubmitButton from "@/components/admin/SubmitButton";
import { readAll } from "@/lib/csv";
import { ITEM_SELECT, JOB_SELECT, mailboxTested, mainReason, type VerifyItem, type VerifyJob } from "@/lib/emailCheck";
import {
  BIZ_PASS, BIZ_WARN, PHASES, STATE_ICON, STATE_STYLE, STATE_TEXT, STEPS, phaseOf, stepStates, tally as tallyOf, type StepState, type StepTally,
} from "@/lib/emailSteps";
import { stopEmailCheck, stopVerifyJob } from "../actions";
import { JobPill, OfflineNote, Pager, ReasonChip, StackBar, StatusBadge, btnGhost, card, n, one, pct, td, th, when } from "./ui";
import { MatchCell, ScoreCell, StateLegend, StepDots, StepDotsHead, StepFunnel, Stepper } from "./steps";
import ScoringGuide from "./ScoringGuide";

// Admin > Email verifier > How it works: one check (a typed email, a list, chosen companies or a full check),
// its stages live (in line → read → rules → domain lookup → mailbox → score → save), how many emails passed /
// got a warning / failed each of the 11 steps, and every email with its 11 step marks, score and business match.

type SP = Record<string, string | string[] | undefined>;
const PAGE = 25;
const RUN_SELECT = "id, source, mode, level, status, step, pairs_total, pairs_done, domains_total, domains_done, counts, error, " +
  "stop_requested, created_at, started_at, finished_at";
const FILTER_STATES: StepState[] = ["fail", "warn", "unknown"];

type CheckRun = Omit<VerifyJob, "kind" | "label" | "business_ids"> & { source: string; mode: string; level: string };
type Entry = {
  ref: string; kind: "single" | "list" | "companies" | "check"; id: number; label: string; sub: string; status: string; step: string;
  pairs_total: number; pairs_done: number; domains_total: number; domains_done: number; counts: Record<string, unknown>;
  error: string; stop_requested: boolean; created_at: string; started_at: string | null; finished_at: string | null; level: string;
};
type Row = {
  key: string; pos?: number; company?: string; email: string; status: string; score: number; reasons: string[]; business: boolean;
  pending: boolean; suggestion: string; domain: string; mx: string; prev?: string; rel?: string; match: string; matchScore: number;
};
type CheckRow = {
  id: number; business_id: number; email: string; email_raw: string; status: string; score: number; reasons: string[] | null;
  suggestion: string; domain: string; mx_provider: string; prev_status: string | null; domain_rel: string;
  business_match: string; match_score: number; businesses: { name: string } | { name: string }[] | null;
};

const SOURCE: Record<string, string> = { worker: "automatic", web: "from this page", cli: "from the PC" };
/** a list / companies check asked the mail servers when its step 6 (smtp) has any answer besides off / skip */
const askedMailbox = (counts: Record<string, unknown> | null) =>
  Object.keys(((counts?.steps as Record<string, Record<string, number>> | undefined)?.smtp) ?? {})
    .some((k) => k !== "off" && k !== "skip");
const fromJob = (j: VerifyJob): Entry => ({
  ...j, ref: `j${j.id}`, kind: j.kind === "companies" ? "companies" : j.pairs_total === 1 ? "single" : "list",
  label: j.label || `#${j.id}`, counts: j.counts ?? {}, level: askedMailbox(j.counts) ? "smtp" : "dns",
  sub: j.kind === "companies" ? "Companies" : j.pairs_total === 1 ? "One email" : `List · ${n(j.pairs_total)}`,
});
const fromRun = (r: CheckRun): Entry => ({
  ...r, ref: `c${r.id}`, kind: "check", label: r.mode === "all" ? "Re-check every email" : "New & changed emails",
  counts: r.counts ?? {}, sub: `Full check · ${SOURCE[r.source] ?? r.source}`,
});
const isActive = (e: Entry | null) => !!e && (e.status === "queued" || e.status === "running");
const at = (e: Entry) => Date.parse(e.started_at ?? e.created_at);
const took = (e: Entry) => {
  if (!e.started_at) return "";
  const s = Math.max(0, Math.round(((e.finished_at ? Date.parse(e.finished_at) : Date.now()) - Date.parse(e.started_at)) / 1000));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
};

export default async function StepsTab({ supabase, sp, online }: { supabase: SupabaseClient; sp: SP; online: boolean }) {
  const ref = one(sp.run);
  const [fStep, fState] = one(sp.sf).split(".");
  const fdef = STEPS.find((s) => s.key === fStep);
  const filter = fdef && FILTER_STATES.includes(fState as StepState) ? { def: fdef, state: fState as StepState } : null;
  const page = Math.max(1, Math.min(1000, Number.parseInt(one(sp.spage) || "1", 10) || 1));

  const [jobsRes, runsRes] = await Promise.all([
    supabase.from("email_verify_jobs").select(JOB_SELECT).order("id", { ascending: false }).limit(10),
    supabase.from("email_check_runs").select(RUN_SELECT).order("id", { ascending: false }).limit(6),
  ]);
  const entries = [
    ...((jobsRes.data ?? []) as unknown as VerifyJob[]).map(fromJob),
    ...((runsRes.data ?? []) as unknown as CheckRun[]).map(fromRun),
  ].sort((a, b) => at(b) - at(a));
  let sel = entries.find((e) => e.ref === ref) ?? null;
  if (!sel && /^[jc]\d+$/.test(ref)) {             // an older one, linked from elsewhere
    const id = Number(ref.slice(1));
    if (ref[0] === "j") {
      const { data } = await supabase.from("email_verify_jobs").select(JOB_SELECT).eq("id", id).maybeSingle();
      if (data) sel = fromJob(data as unknown as VerifyJob);
    } else {
      const { data } = await supabase.from("email_check_runs").select(RUN_SELECT).eq("id", id).maybeSingle();
      if (data) sel = fromRun(data as unknown as CheckRun);
    }
  }
  sel ??= entries.find(isActive) ?? entries[0] ?? null;

  const href = (change: Record<string, string | number> = {}) => {
    const p = new URLSearchParams({ tab: "steps" });
    const v = { run: sel?.ref ?? "", sf: filter ? `${filter.def.key}.${filter.state}` : "", spage: page, ...change };
    for (const [k, x] of Object.entries(v)) if (x !== "" && !(k === "spage" && Number(x) <= 1)) p.set(k, String(x));
    return "/admin/emails?" + p.toString();
  };

  // ---- step counts: kept by the email checker (counts.steps); older lists are counted here from their emails
  let tally = (sel?.counts?.steps ?? null) as StepTally | null;
  const emailsJob = sel?.kind === "single" || sel?.kind === "list";
  if (sel && !tally && emailsJob && sel.status !== "queued") {
    const { rows } = await readAll<{ reasons: string[] | null; company: string; website: string; status: string }>((from, to) =>
      supabase.from("email_verify_items").select("reasons, company, website, status").eq("job_id", sel.id).order("pos").range(from, to));
    tally = tallyOf(rows.map((r) => ({ reasons: r.reasons, business: !!(r.company || r.website), pending: r.status === "pending" })));
  }
  const total = tally ? Object.values(tally.format ?? {}).reduce((a, b) => a + (b ?? 0), 0) : 0;
  const reached = total - (tally?.looks_real?.skip ?? 0);
  const cnt = (k: string) => Number(sel?.counts?.[k] ?? 0);
  const STATUSES = ["verified", "unverified", "risky", "invalid", "suppressed", "unknown"];
  const old = cnt("likely_good") + cnt("deliverable_unverified") + cnt("valid");   // checked with older rules
  const stTotal = STATUSES.reduce((a, k) => a + cnt(k), 0) + old;
  // step 10 warns when a free email is not on the company's own website, the domain is one letter away from the
  // website's, or nothing ties the email to the company
  const bizWarn = (items: boolean) => `reasons.ov.{free_not_on_site,near_site_domain},and(reasons.ov.{${BIZ_WARN.join(",")}},` +
    `reasons.not.ov.{${BIZ_PASS.join(",")}}${items ? ",or(company.neq.,website.neq.)" : ""})`;
  const unknownOf = (key: string) => key === "smtp" ? ["smtp_no_connect", "smtp_ip_blocked", "smtp_not_probed"]
    : key === "mailbox" ? ["smtp_unknown", "smtp_no_connect", "smtp_ip_blocked", "smtp_not_probed"]
    : key === "catch_all" ? ["catch_all_unclear"] : key === "mail_server" ? ["dns_failed", "unreachable_domain"] : ["dns_failed"];

  // ---- the emails of this check (a list: its items; companies / full check: the results saved while it ran)
  let rows: Row[] = [], rowTotal = 0, rowErr = "";
  if (sel && sel.status !== "queued") {
    if (emailsJob) {
      let q = supabase.from("email_verify_items").select(ITEM_SELECT, { count: "exact" }).eq("job_id", sel.id);
      if (filter?.state === "fail") q = q.overlaps("reasons", filter.def.fail);
      if (filter?.state === "warn") q = filter.def.key === "business" ? q.or(bizWarn(true)) : q.overlaps("reasons", filter.def.warn);
      if (filter?.state === "unknown") q = q.overlaps("reasons", unknownOf(filter.def.key));
      const { data, count, error } = await q.order("pos").range((page - 1) * PAGE, page * PAGE - 1);
      rowErr = error?.message ?? "";
      rowTotal = count ?? 0;
      rows = ((data ?? []) as unknown as VerifyItem[]).map((x) => ({
        key: String(x.id), pos: x.pos, email: x.email || x.email_raw, status: x.status, score: x.score, reasons: x.reasons ?? [],
        business: !!(x.company || x.website), pending: x.status === "pending", suggestion: x.suggestion, domain: x.domain,
        mx: x.mx_provider, company: [x.company, x.website].filter(Boolean).join(" · "), match: x.business_match, matchScore: x.match_score,
      }));
    } else {
      const from = new Date(Date.parse(sel.started_at ?? sel.created_at) - 5000).toISOString();
      const to = new Date((sel.finished_at ? Date.parse(sel.finished_at) : Date.now()) + 5000).toISOString();
      let q = supabase.from("email_checks")
        .select("id, business_id, email, email_raw, status, score, reasons, suggestion, domain, mx_provider, prev_status, domain_rel, " +
          "business_match, match_score, businesses(name)", { count: "exact" })
        .eq("is_current", true).gte("checked_at", from).lte("checked_at", to);
      if (filter?.state === "fail") q = q.overlaps("reasons", filter.def.fail);
      if (filter?.state === "warn") q = filter.def.key === "business" ? q.or(bizWarn(false)) : q.overlaps("reasons", filter.def.warn);
      if (filter?.state === "unknown") q = q.overlaps("reasons", unknownOf(filter.def.key));
      const { data, count, error } = await q.order("checked_at", { ascending: false }).order("id").range((page - 1) * PAGE, page * PAGE - 1);
      rowErr = error?.message ?? "";
      rowTotal = count ?? 0;
      rows = ((data ?? []) as unknown as CheckRow[]).map((x) => {
        const b = Array.isArray(x.businesses) ? x.businesses[0] : x.businesses;
        return {
          key: String(x.id), email: x.email || x.email_raw, status: x.status, score: x.score, reasons: x.reasons ?? [], business: true,
          pending: false, suggestion: x.suggestion, domain: x.domain, mx: x.mx_provider, company: b?.name ?? `#${x.business_id}`,
          prev: x.prev_status && x.prev_status !== x.status ? x.prev_status : undefined, rel: x.domain_rel,
          match: x.business_match, matchScore: x.match_score,
        };
      });
    }
  }

  const live = isActive(sel);
  const cur = sel ? phaseOf(sel.step, sel.status) : 0;
  const listErr = [jobsRes.error?.message, runsRes.error?.message].filter(Boolean);

  return (
    <div className="space-y-4">
      {live && <div className="flex justify-end"><AutoRefresh seconds={3} /></div>}
      {live && !online && <OfflineNote />}
      {listErr.length > 0 && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{listErr.join(" · ")}</div>}

      <ScoringGuide />

      <div className="grid items-start gap-4 lg:grid-cols-[250px_minmax(0,1fr)]">
        {/* ---------------- recent checks ---------------- */}
        <aside className={`${card} overflow-hidden`}>
          <div className="border-b border-slate-100 px-3 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Recent checks</div>
          <ul className="max-h-[560px] divide-y divide-slate-100 overflow-y-auto">
            {entries.length === 0 && <li className="px-3 py-6 text-center text-sm text-slate-500">Nothing checked yet.</li>}
            {entries.map((e) => (
              <li key={e.ref}>
                <Link href={`/admin/emails?tab=steps&run=${e.ref}`} aria-current={e.ref === sel?.ref ? "true" : undefined}
                      className={`block border-l-2 px-3 py-2 transition ${e.ref === sel?.ref ? "border-indigo-500 bg-indigo-50/60" : "border-transparent hover:bg-slate-50"}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0 truncate text-sm font-medium text-slate-800" title={e.label}>{e.label}</span>
                    <JobPill s={e.status} />
                  </div>
                  <div className="truncate text-xs text-slate-500">{e.sub} · {when(e.started_at ?? e.created_at)}</div>
                </Link>
              </li>
            ))}
          </ul>
        </aside>

        <div className="min-w-0 space-y-4">
          {!sel ? (
            <section className={`${card} p-4`}>
              <p className="text-sm text-slate-600">Verify an email or a list on the <Link href="/admin/emails?tab=verify" className="font-medium text-indigo-600 hover:underline">Verify</Link> tab: every step it goes through shows up here.</p>
              <div className="mt-4"><StepFunnel tally={null} /></div>
            </section>
          ) : (
            <>
              {/* ---------------- what it is doing ---------------- */}
              <section className={`${card} space-y-4 p-4`}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h2 className="truncate text-base font-semibold text-slate-900" title={sel.label}>{sel.label}</h2>
                      <JobPill s={sel.status} />
                    </div>
                    <p className="text-xs text-slate-500">
                      #{sel.id} · {sel.sub}{sel.pairs_total ? ` · ${n(sel.pairs_total)} emails` : ""} · {sel.started_at ? `started ${when(sel.started_at)}` : `added ${when(sel.created_at)}`}
                      {took(sel) ? ` · ${sel.finished_at ? "took" : "running for"} ${took(sel)}` : ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {live && (
                      <form action={sel.kind === "check" ? stopEmailCheck : stopVerifyJob}>
                        <input type="hidden" name="id" value={sel.id} />
                        <input type="hidden" name="back" value={href()} />
                        <SubmitButton className={`${btnGhost} !py-1.5 text-rose-700`} disabled={sel.stop_requested} pendingText="…">
                          {sel.stop_requested ? "Stopping…" : sel.status === "queued" ? "Cancel" : "Stop"}
                        </SubmitButton>
                      </form>
                    )}
                    {emailsJob && sel.status !== "queued" && <Link href={`/admin/emails?tab=verify&job=${sel.id}`} className={`${btnGhost} !py-1.5`}>Open in Verify</Link>}
                  </div>
                </div>

                <Stepper run={sel} />

                {live && (
                  <p className="rounded-md bg-blue-50 px-3 py-2 text-sm text-blue-900">
                    <b className="font-semibold">Now: {PHASES[Math.min(cur, PHASES.length - 1)].label}.</b> {PHASES[Math.min(cur, PHASES.length - 1)].what}
                    {sel.status === "queued" && !online ? " (the email checker is offline)" : ""}
                  </p>
                )}
                {sel.error && <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">{sel.error}</p>}

                {tally && total > 0 && (
                  <div className="grid gap-3 border-t border-slate-100 pt-3 sm:grid-cols-[auto_1fr] sm:items-center">
                    <div className="flex items-center gap-2 text-sm text-slate-700">
                      <b className="tabular-nums text-slate-900">{n(total)}</b> emails
                      <span className="text-slate-300" aria-hidden="true">→</span>
                      <b className="tabular-nums text-slate-900">{n(reached)}</b> passed the must-pass steps ({pct(reached, total)})
                    </div>
                    {stTotal > 0 && (
                      <div className="flex min-w-0 items-center gap-3">
                        <div className="flex-1"><StackBar total={stTotal} parts={[...STATUSES.map((k) => ({ key: k, value: cnt(k) })), { key: "old", value: old }]} /></div>
                        <span className="shrink-0 text-xs tabular-nums text-slate-600">
                          ✓ {n(cnt("verified"))} verified · ✉ {n(cnt("unverified"))} unverified · ! {n(cnt("risky"))} risky · ✕ {n(cnt("invalid"))} invalid
                          {cnt("unknown") ? ` · ? ${n(cnt("unknown"))} unknown` : ""}{cnt("suppressed") ? ` · ⊘ ${n(cnt("suppressed"))} do not contact` : ""}
                          {old ? ` · ${n(old)} older rules` : ""}
                        </span>
                      </div>
                    )}
                  </div>
                )}
              </section>

              {/* ---------------- each step ---------------- */}
              <section className={`${card} p-4`}>
                <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="text-sm font-semibold text-slate-900">Step by step</h2>
                  <span className="text-xs text-slate-500">{tally ? "click a ✕ or ! number to see those emails" : sel.status === "queued" ? "starts when the email checker picks it up" : "step counts were not kept for this older check: run a new one"}</span>
                </div>
                <StepFunnel tally={tally} sel={filter ? `${filter.def.key}.${filter.state}` : ""}
                            href={(step, st) => href({ sf: filter && filter.def.key === step && filter.state === st ? "" : `${step}.${st}`, spage: 1 })} />
              </section>

              {/* ---------------- every email ---------------- */}
              {sel.status !== "queued" && (
                <section className={card}>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-sm font-semibold text-slate-900">{emailsJob ? "Emails" : "Emails saved by this check"}</h2>
                      {filter && (
                        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${STATE_STYLE[filter.state]}`}>
                          {STATE_ICON[filter.state]} {filter.def.n}. {filter.def.label}: {STATE_TEXT[filter.state]}
                          <Link href={href({ sf: "", spage: 1 })} className="ml-1 font-bold hover:opacity-70" aria-label="Show all emails">×</Link>
                        </span>
                      )}
                    </div>
                    <StateLegend />
                  </div>
                  {rowErr && <div className="bg-red-50 px-4 py-2 text-sm text-red-700">{rowErr}</div>}
                  <div className="overflow-x-auto">
                    <table className="w-full border-separate border-spacing-0 text-sm">
                      <thead>
                        <tr>
                          <th className={th}>{emailsJob ? "#" : "Company"}</th>
                          <th className={th}>Email</th>
                          <th className={th}><div className="mb-0.5">Steps</div><StepDotsHead /></th>
                          <th className={th}>Status</th>
                          <th className={th}>Score</th>
                          <th className={th}>Match</th>
                          <th className={th}>Why</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.length === 0 && (
                          <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-500">
                            {filter ? "No email here." : emailsJob ? "No email yet." : live ? "Results show here when this check saves them (stage Save)." : "This check saved no new or changed result: every email had the same answer as before."}
                          </td></tr>
                        )}
                        {rows.map((r) => (
                          <tr key={r.key} className="hover:bg-slate-50/70">
                            <td className={`${td} ${emailsJob ? "w-10 text-xs tabular-nums text-slate-400" : "max-w-[200px] truncate text-slate-700"}`} title={r.company}>{emailsJob ? r.pos : r.company}</td>
                            <td className={`${td} max-w-[260px]`}>
                              <div className="truncate font-medium text-slate-800" title={r.email}>{r.email}</div>
                              {r.suggestion && <div className="truncate text-xs text-amber-700">did you mean {r.suggestion}?</div>}
                              {emailsJob && r.company && <div className="truncate text-xs text-slate-500">{r.company}</div>}
                            </td>
                            <td className={td}><StepDots states={stepStates(r.reasons, r.business, r.pending)} reasons={r.reasons} info={{ domain: r.domain, mx: r.mx, suggestion: r.suggestion }} /></td>
                            <td className={`${td} whitespace-nowrap`}>
                              <StatusBadge s={r.status} tested={mailboxTested(r.reasons)} />
                              {r.prev && <div className="mt-0.5 text-[11px] text-slate-400">was {r.prev}</div>}
                            </td>
                            <td className={`${td} tabular-nums text-slate-800`}><ScoreCell score={r.score} reasons={r.reasons} pending={r.pending} status={r.status} /></td>
                            <td className={td}>{r.pending ? "" : <MatchCell match={r.match} score={r.matchScore} reasons={r.reasons} rel={r.rel} />}</td>
                            <td className={`${td} max-w-[260px]`}><ReasonChip code={mainReason(r.reasons, r.status, r.business)} /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="flex items-center justify-between px-4 py-2 text-xs text-slate-500">
                    <span>{n(rowTotal)} emails</span>
                    <Pager page={page} pages={Math.max(1, Math.ceil(rowTotal / PAGE))} href={(p) => href({ spage: p })} />
                  </div>
                </section>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
