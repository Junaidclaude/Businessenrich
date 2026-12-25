import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import SubmitButton from "@/components/admin/SubmitButton";
import { MAILBOX_NOTE, MATCH_HELP, REASON_TONE, reasonText } from "@/lib/emailCheck";
import { requestEmailCheck, stopEmailCheck } from "../actions";
import { JobPill, Kpi, OfflineNote, StackBar, StatusBadge, btnGhost, btnPrimary, card, label, n, pct, when } from "./ui";
import { Stepper } from "./steps";

/** the view email_check_progress (engine/sql/email_check_9.sql) */
export type Progress = {
  pairs_total: number; pairs_done: number; never_checked: number; needs_retry: number; old_version: number;
  verified: number; unverified: number; risky: number; unknown: number; invalid: number; suppressed: number;
  businesses_with_email: number; businesses_verified: number; businesses_unverified: number; businesses_risky: number;
  businesses_unknown: number; businesses_invalid: number; businesses_suppressed: number; domains_checked: number;
  domains_failed: number; last_checked_at: string | null; algo_version: number | null;
  match_high: number; match_medium: number; match_low: number;
  businesses_match_high: number; businesses_match_medium: number; businesses_match_low: number;
  // older rules: 0 once everything is checked again
  likely_good: number; deliverable: number; valid: number;
};
type Run = {
  id: number; source: string; mode: string; level: string; status: string; step: string; pairs_total: number;
  pairs_done: number; domains_total: number; domains_done: number; counts: Record<string, number | string>;
  error: string; stop_requested: boolean; created_at: string; started_at: string | null; finished_at: string | null;
};

export default async function OverviewTab({ supabase, p, online }: { supabase: SupabaseClient; p: Progress | null; online: boolean }) {
  const [runsRes, reasonRes, provRes, dncRes] = await Promise.all([
    supabase.from("email_check_runs").select("*").order("id", { ascending: false }).limit(6),
    supabase.from("email_check_reason_counts").select("reason, status, emails"),
    supabase.from("email_check_provider_counts").select("provider, emails, verified, unverified").order("emails", { ascending: false }).limit(8),
    supabase.from("email_checks").select("id", { count: "exact", head: true }).eq("is_current", true).eq("do_not_contact", true),
  ]);
  const runs = (runsRes.data ?? []) as Run[];
  const act = runs.find((x) => x.status === "queued" || x.status === "running");
  const reasons = (reasonRes.data ?? []) as { reason: string; status: string; emails: number }[];
  const providers = (provRes.data ?? []) as { provider: string; emails: number; verified: number; unverified: number }[];
  const bad = (s: string) => reasons.filter((x) => x.status === s && REASON_TONE[x.reason] === "bad").sort((a, b) => b.emails - a.emails).slice(0, 6);
  const all = p?.pairs_total ?? 0, done = p?.pairs_done ?? 0;
  const st = (s: string) => `/admin/emails?tab=database&es=${s}`;
  const bm = (m: string) => `/admin/emails?tab=database&bm=${m}`;
  const old = (p?.likely_good ?? 0) + (p?.deliverable ?? 0) + (p?.valid ?? 0);
  const usable = (p?.match_high ?? 0) + (p?.match_medium ?? 0) + (p?.match_low ?? 0);

  return (
    <div className="space-y-4">
      {act && <div className="flex justify-end"><AutoRefresh seconds={5} /></div>}
      {act && !online && <OfflineNote />}

      <section className={`${card} space-y-3 p-4`}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">All collected emails</h2>
          <span className="text-xs text-slate-500">rules v{p?.algo_version ?? "–"} · last check {when(p?.last_checked_at)}</span>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
          <Kpi title="Checked" value={done} sub={`of ${n(all)} (${pct(done, all)})`} />
          <Kpi title="Verified" status="verified" value={p?.verified ?? 0} sub={`${pct(p?.verified ?? 0, all)} · mailbox accepted`} href={st("verified")} />
          <Kpi title="Unverified" status="unverified" value={p?.unverified ?? 0} sub={`${pct(p?.unverified ?? 0, all)} · mailbox not tested`} href={st("unverified")} />
          <Kpi title="Risky" status="risky" value={p?.risky ?? 0} sub={`${pct(p?.risky ?? 0, all)} · accept-all, parked`} href={st("risky")} />
          <Kpi title="Invalid" status="invalid" value={p?.invalid ?? 0} sub={pct(p?.invalid ?? 0, all)} href={st("invalid")} />
          <Kpi title="Unknown" status="unknown" value={p?.unknown ?? 0} sub="no clear answer yet" href={st("unknown")} />
          <Kpi title="Not checked yet" status="none" value={p?.never_checked ?? 0} sub="checked within 5 min" href={st("unchecked")} />
          <Kpi title="Do not contact" status="suppressed" value={dncRes.count ?? 0} sub="never exported" href={st("suppressed")} />
        </div>
        <StackBar total={all} parts={[{ key: "verified", value: p?.verified ?? 0 }, { key: "unverified", value: p?.unverified ?? 0 },
          { key: "risky", value: p?.risky ?? 0 }, { key: "invalid", value: p?.invalid ?? 0 }, { key: "suppressed", value: p?.suppressed ?? 0 },
          { key: "unknown", value: p?.unknown ?? 0 }, { key: "old", value: old }, { key: "unchecked", value: p?.never_checked ?? 0 }]} />
        <p className="text-xs text-slate-500">
          Companies: <b className="text-slate-700">{n(p?.businesses_verified)}</b> have a verified email ({pct(p?.businesses_verified ?? 0, p?.businesses_with_email ?? 0)}),
          {" "}{n(p?.businesses_unverified)} at best an unverified one, {n(p?.businesses_risky)} only a risky one,
          {" "}{n(p?.businesses_unknown)} wait for an answer, {n(p?.businesses_invalid)} only invalid ones, of {n(p?.businesses_with_email)} with an email ·
          {" "}{n(p?.domains_checked)} domains looked up{p?.domains_failed ? ` (${n(p.domains_failed)} gave no answer, asked again after 12 hours)` : ""}
          {old ? ` · ${n(old)} still checked with older rules` : ""}.
        </p>
        <p className="text-xs text-slate-500">{MAILBOX_NOTE}</p>
      </section>

      <section className={`${card} space-y-3 p-4`}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Business match</h2>
          <span className="text-xs text-slate-500">does the email fit the company it was found on? (usable emails: not invalid, not do-not-contact)</span>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          <Kpi title="High match" value={p?.match_high ?? 0} sub={`${pct(p?.match_high ?? 0, usable)} · 70+`} href={bm("high")} />
          <Kpi title="Medium match" value={p?.match_medium ?? 0} sub={`${pct(p?.match_medium ?? 0, usable)} · 50–69`} href={bm("medium")} />
          <Kpi title="Low match" value={p?.match_low ?? 0} sub={`${pct(p?.match_low ?? 0, usable)} · below 50`} href={bm("low")} />
          <Kpi title="Companies: high" value={p?.businesses_match_high ?? 0} sub="best email fits well" href={bm("high")} />
          <Kpi title="Companies: medium" value={p?.businesses_match_medium ?? 0} sub="best email: some link" href={bm("medium")} />
          <Kpi title="Companies: low" value={p?.businesses_match_low ?? 0} sub="best email: weak link" href={bm("low")} />
        </div>
        <p className="text-xs text-slate-500">
          <b className="text-slate-700">High:</b> {MATCH_HELP.high}. <b className="text-slate-700">Medium:</b> {MATCH_HELP.medium}.{" "}
          <b className="text-slate-700">Low:</b> {MATCH_HELP.low}.
        </p>
      </section>

      <div className="grid gap-4 lg:grid-cols-3">
        <section className={`${card} p-4`}>
          <h2 className="text-sm font-semibold text-slate-900">Full check</h2>
          <p className="mt-0.5 text-xs text-slate-500">New emails are checked by themselves every 5 minutes while the worker runs.</p>
          {act ? (
            <div className="mt-3 space-y-2 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2">#{act.id} <JobPill s={act.status} /></span>
                <form action={stopEmailCheck}>
                  <input type="hidden" name="id" value={act.id} />
                  <SubmitButton className="text-xs font-semibold text-rose-600 hover:underline" disabled={act.stop_requested} pendingText="…">
                    {act.stop_requested ? "Stopping…" : act.status === "queued" ? "Cancel" : "Stop"}
                  </SubmitButton>
                </form>
              </div>
              <Stepper run={act} compact />
              <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
                <span className="truncate">{act.step || "starting"}</span>
                <Link href={`/admin/emails?tab=steps&run=c${act.id}`} className="shrink-0 font-semibold text-indigo-600 hover:underline">Step by step →</Link>
              </div>
            </div>
          ) : (
            <form action={requestEmailCheck} className="mt-3 space-y-2">
              <input type="hidden" name="level" value="dns" />
              <input type="hidden" name="back" value="/admin/emails?tab=steps" />
              <SubmitButton name="mode" value="new" className={`${btnPrimary} w-full`} pendingText="Starting…">Check new &amp; changed</SubmitButton>
              <SubmitButton name="mode" value="all" className={`${btnGhost} w-full`} pendingText="Starting…">Re-check everything (~10 min)</SubmitButton>
            </form>
          )}
          <div className={`${label} mt-4`}>Recent</div>
          <ul className="mt-1 divide-y divide-slate-100 text-xs">
            {runs.length === 0 && <li className="py-1.5 text-slate-500">None yet.</li>}
            {runs.map((x) => (
              <li key={x.id} className="flex items-center justify-between gap-2 py-1.5">
                <Link href={`/admin/emails?tab=steps&run=c${x.id}`} className="min-w-0 truncate text-slate-600 hover:text-indigo-700 hover:underline">#{x.id} · {x.source} · {x.mode === "all" ? "everything" : "new"} · {when(x.started_at ?? x.created_at)}
                  {x.counts?.new !== undefined ? ` · ${n(Number(x.counts.new))} new, ${n(Number(x.counts.changed))} changed` : ""}</Link>
                <JobPill s={x.status} />
              </li>
            ))}
          </ul>
        </section>

        {(["invalid", "risky"] as const).map((s) => (
          <section key={s} className={`${card} p-4`}>
            <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">Why <StatusBadge s={s} note={false} /></h2>
            <ul className="mt-2 space-y-0.5 text-sm">
              {bad(s).length === 0 && <li className="text-slate-500">Nothing yet.</li>}
              {bad(s).map((x) => (
                <li key={x.reason} className="flex justify-between gap-3 rounded px-1 py-0.5">
                  <span className="min-w-0 truncate text-slate-700" title={reasonText(x.reason)}>{reasonText(x.reason)}</span>
                  <span className="tabular-nums text-slate-500">{n(x.emails)}</span>
                </li>
              ))}
            </ul>
            {s === "risky" && providers.length > 0 && (
              <>
                <div className={`${label} mt-4`}>Mail providers</div>
                <ul className="mt-1 space-y-0.5 text-sm">
                  {providers.slice(0, 5).map((x) => (
                    <li key={x.provider} className="flex justify-between gap-3 px-1">
                      <span className="truncate text-slate-700">{x.provider}</span>
                      <span className="tabular-nums text-slate-500" title={`${n(x.verified)} verified, ${n(x.unverified)} unverified`}>{n(x.emails)}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        ))}
      </div>

      <p className="text-xs text-slate-500">
        How every test scores, and how the business match is made: <Link href="/admin/emails?tab=steps" className="font-medium text-indigo-600 hover:underline">How it works</Link>.
        No email is ever sent. <Link href="/admin/emails?tab=verify" className="font-medium text-indigo-600 hover:underline">Try one</Link>
      </p>
    </div>
  );
}
