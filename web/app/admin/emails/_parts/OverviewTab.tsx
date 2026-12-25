import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import SubmitButton from "@/components/admin/SubmitButton";
import { MAILBOX_NOTE, REASON_TONE, reasonText } from "@/lib/emailCheck";
import { requestEmailCheck, stopEmailCheck } from "../actions";
import { JobPill, Kpi, OfflineNote, StackBar, StatusBadge, btnGhost, btnPrimary, card, label, n, pct, when } from "./ui";
import { Stepper } from "./steps";

export type Progress = {
  pairs_total: number; pairs_done: number; never_checked: number; needs_retry: number; old_version: number;
  likely_good: number; deliverable: number; risky: number; unknown: number; invalid: number;
  businesses_with_email: number; businesses_likely_good: number; businesses_deliverable: number; businesses_risky: number;
  businesses_unknown: number; businesses_invalid: number; domains_checked: number; domains_failed: number;
  last_checked_at: string | null; algo_version: number | null;
  valid: number; businesses_valid: number;   // old rules (before v2): 0 after a full re-check
};
type Run = {
  id: number; source: string; mode: string; level: string; status: string; step: string; pairs_total: number;
  pairs_done: number; domains_total: number; domains_done: number; counts: Record<string, number | string>;
  error: string; stop_requested: boolean; created_at: string; started_at: string | null; finished_at: string | null;
};

export default async function OverviewTab({ supabase, p, online }: { supabase: SupabaseClient; p: Progress | null; online: boolean }) {
  // mailbox check API (engine/email_qev.py, email_check_7.sql): today's calls (UTC day) + queue + answers
  const api = (f: (q: ReturnType<typeof apiQ>) => ReturnType<typeof apiQ>) => f(apiQ());
  const apiQ = () => supabase.from("email_api_checks").select("email", { count: "exact", head: true });
  const today = new Date().toISOString().slice(0, 10);
  const [runsRes, reasonRes, provRes, useRes, qRes, vRes, iRes, uRes, caRes, dncRes] = await Promise.all([
    supabase.from("email_check_runs").select("*").order("id", { ascending: false }).limit(6),
    supabase.from("email_check_reason_counts").select("reason, status, emails"),
    supabase.from("email_check_provider_counts").select("provider, emails, likely_good, deliverable").order("emails", { ascending: false }).limit(8),
    supabase.from("email_api_usage").select("calls, charged, credits_left, last_error").eq("day", today).maybeSingle(),
    api((q) => q.eq("state", "queued")), api((q) => q.eq("result", "valid")), api((q) => q.eq("result", "invalid")),
    api((q) => q.eq("result", "unknown")), api((q) => q.eq("accept_all", true)),
    supabase.from("email_checks").select("id", { count: "exact", head: true }).eq("is_current", true).eq("do_not_contact", true),
  ]);
  const use = (useRes.data ?? null) as { calls: number; charged: number; credits_left: number | null; last_error: string } | null;
  const apiErr = [useRes, qRes, dncRes].find((r) => r.error)?.error?.message;
  const runs = (runsRes.data ?? []) as Run[];
  const act = runs.find((x) => x.status === "queued" || x.status === "running");
  const reasons = (reasonRes.data ?? []) as { reason: string; status: string; emails: number }[];
  const providers = (provRes.data ?? []) as { provider: string; emails: number; likely_good: number; deliverable: number }[];
  const bad = (s: string) => reasons.filter((x) => x.status === s && REASON_TONE[x.reason] === "bad").sort((a, b) => b.emails - a.emails).slice(0, 6);
  const all = p?.pairs_total ?? 0, done = p?.pairs_done ?? 0;
  const st = (s: string) => `/admin/emails?tab=database&es=${s}`;

  return (
    <div className="space-y-4">
      {act && <div className="flex justify-end"><AutoRefresh seconds={5} /></div>}
      {act && !online && <OfflineNote />}

      <section className={`${card} space-y-3 p-4`}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">All collected emails</h2>
          <span className="text-xs text-slate-500">rules v{p?.algo_version ?? "–"} · last check {when(p?.last_checked_at)}</span>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
          <Kpi title="Checked" value={done} sub={`of ${n(all)} (${pct(done, all)})`} />
          <Kpi title="Likely good" status="likely_good" value={p?.likely_good ?? 0} sub={`${pct(p?.likely_good ?? 0, all)} · score 70+`} href={st("likely_good")} />
          <Kpi title="Deliverable" status="deliverable_unverified" value={p?.deliverable ?? 0} sub={`${pct(p?.deliverable ?? 0, all)} · not verified`} href={st("deliverable_unverified")} />
          <Kpi title="Risky" status="risky" value={p?.risky ?? 0} sub={`${pct(p?.risky ?? 0, all)} · below 50`} href={st("risky")} />
          <Kpi title="Invalid" status="invalid" value={p?.invalid ?? 0} sub={pct(p?.invalid ?? 0, all)} href={st("invalid")} />
          <Kpi title="Unknown" status="unknown" value={p?.unknown ?? 0} sub="no DNS answer yet" href={st("unknown")} />
          <Kpi title="Not checked yet" status="none" value={p?.never_checked ?? 0} sub="checked within 5 min" href={st("unchecked")} />
        </div>
        <StackBar total={all} parts={[{ key: "likely_good", value: p?.likely_good ?? 0 }, { key: "deliverable_unverified", value: p?.deliverable ?? 0 },
          { key: "risky", value: p?.risky ?? 0 }, { key: "invalid", value: p?.invalid ?? 0 }, { key: "unknown", value: p?.unknown ?? 0 },
          { key: "valid", value: p?.valid ?? 0 }, { key: "unchecked", value: p?.never_checked ?? 0 }]} />
        <p className="text-xs text-slate-500">
          Companies: <b className="text-slate-700">{n(p?.businesses_likely_good)}</b> have a likely good email ({pct(p?.businesses_likely_good ?? 0, p?.businesses_with_email ?? 0)}),
          {" "}{n(p?.businesses_deliverable)} at best a deliverable one, {n(p?.businesses_risky)} only a risky one,
          {" "}{n(p?.businesses_unknown)} wait for a DNS answer, {n(p?.businesses_invalid)} only invalid ones, of {n(p?.businesses_with_email)} with an email ·
          {" "}{n(p?.domains_checked)} domains looked up{p?.domains_failed ? ` (${n(p.domains_failed)} gave no answer, asked again after 12 hours)` : ""}.
        </p>
        <p className="text-xs text-slate-500">{MAILBOX_NOTE}</p>
      </section>

      <section className={`${card} space-y-3 p-4`}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Mailbox check (QuickEmailVerification API)</h2>
          <span className="text-xs text-slate-500">after the free checks, only likely good + deliverable emails · best first · 100 a day</span>
        </div>
        {apiErr ? <p className="text-xs text-red-700">Could not read: {apiErr}{/email_api|do_not_contact/i.test(apiErr) ? " (has engine/sql/email_check_7.sql been run?)" : ""}</p> : (
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
            <Kpi title="Calls today" value={use?.calls ?? 0} sub={`${use?.charged ?? 0} charged · UTC day`} />
            <Kpi title="Credits left" value={use?.credits_left ?? 0} sub={use?.credits_left == null ? "not known yet" : "from the API"} />
            <Kpi title="In the queue" value={qRes.count ?? 0} sub="wait for the next days" />
            <Kpi title="Mailbox OK" status="likely_good" value={vRes.count ?? 0} sub={`${n(caRes.count ?? 0)} of them catch-all`} />
            <Kpi title="Mailbox rejected" status="invalid" value={iRes.count ?? 0} sub="now invalid" />
            <Kpi title="No clear answer" status="unknown" value={uRes.count ?? 0} sub="status kept, asked again in 7 days" />
            <Kpi title="Do not contact" status="suppressed" value={dncRes.count ?? 0} sub="never exported" href={st("suppressed")} />
          </div>
        )}
        {use?.last_error && <p className="text-xs text-red-700">Last API problem today: {use.last_error}</p>}
        <p className="text-xs text-slate-500">
          Off until <code>EMAIL_QEV_KEY</code> is in engine/.env. Answers are kept 180 days. Rejected = invalid; a catch-all
          server keeps the score limits; no clear answer keeps the old status.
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
                      <span className="tabular-nums text-slate-500" title={`${n(x.likely_good)} likely good, ${n(x.deliverable)} deliverable`}>{n(x.emails)}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        ))}
      </div>

      <details className={`${card} p-4 text-sm text-slate-700`}>
        <summary className="cursor-pointer font-semibold text-slate-900">How the score works (rules v2)</summary>
        <div className="mt-2 grid gap-4 md:grid-cols-2">
          <div className="space-y-1">
            <p className="font-medium text-slate-900">Emails of your companies (start 40)</p>
            <ul className="list-disc space-y-0.5 pl-5 text-slate-600">
              <li>Same domain as the website <b>+30</b>; email carries the company or website name <b>+22</b> (part +10); Gmail-type with the name +22 (part +10), without it 0 (no minus); another domain −10. A person&apos;s name from the company&apos;s site in it <b>+15</b>.</li>
              <li>Where it was found: the company&apos;s own listing +8, its website +5, Facebook +3, a contact / about page +5, structured data +3 (together at most 12); the same email in 2 of Overture / Google / the website +10, in all 3 +15 (all of it at most 20).</li>
              <li>Mail server found <b>+15</b>; only an A / AAAA address −10; looks random −15.</li>
              <li>The same email on 3+ unrelated companies <b>−50</b>; in a &ldquo;site by / designed by&rdquo; credit <b>−40</b> (the web designer); also on an unrelated company −10.</li>
              <li>A free-mail address (Gmail, Outlook…) that is not on the company&apos;s own website stays at most 69: <b>deliverable, not verified</b>.</li>
            </ul>
          </div>
          <div className="space-y-1">
            <p className="font-medium text-slate-900">A typed or uploaded email (start 50)</p>
            <ul className="list-disc space-y-0.5 pl-5 text-slate-600">
              <li>Mail server found <b>+15</b>; only an A / AAAA address −5; looks random −20.</li>
              <li><b>Never likely good without proof:</b> nobody published this address and the mailbox was not asked (port 25 is closed here), so it stays at most 69: <b>deliverable, not verified</b>. junid@gmail.com and junaid@gmail.com look the same until a mail server or a verification service answers.</li>
              <li>Free email and role addresses (info@) are shown, not punished.</li>
              <li>Given a company / website too: the company rules on the left are used (still at most 69).</li>
            </ul>
          </div>
        </div>
        <p className="mt-3 text-slate-600"><b>Likely good</b> 70+ · <b>deliverable, not verified</b> 50–69 · <b>risky</b> below 50, also a domain that gave no DNS answer on 5 runs over 14+ days · <b>unknown</b> = DNS gave no answer yet (asked again after 12 hours, never invalid) · <b>invalid</b> only when a must-pass step fails: not an email, template address, throw-away service, typo, domain missing or taking no mail, no-reply. No email is ever sent.{" "}
          <Link href="/admin/emails?tab=verify" className="font-medium text-indigo-600 hover:underline">Try one</Link></p>
      </details>
    </div>
  );
}
