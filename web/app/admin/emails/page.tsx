import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import VerifyTab from "./_parts/VerifyTab";
import DatabaseTab from "./_parts/DatabaseTab";
import OverviewTab, { type Progress } from "./_parts/OverviewTab";
import StepsTab from "./_parts/StepsTab";
import FindTab from "./_parts/FindTab";
import { CheckerBadge, IpStatus, checkerOnline, n, one, type Beat, type SmtpHost } from "./_parts/ui";

export const dynamic = "force-dynamic";

// Admin > Email check: Hunter-style email verifier.
//   Verify          one typed email (answer in seconds) and bulk lists (paste / CSV upload, progress, CSV download)
//   Find email      a person's address at a company: the usual name patterns asked at its mail server
//   Database emails your companies' emails by keyword / category / place / business match: how many are verified /
//                   unverified / risky / unknown / invalid / not checked, tick rows and validate them
//   Overview        all emails, business match, full checks, why emails fail
//   How it works    the score and match rules; one check live: its stages, how many emails passed / failed each of the
//                   11 steps, every email
// The checking runs on the PC (engine/email_validate.py --serve, started by the worker); this page adds jobs and
// shows their progress. Everything runs as the logged-in admin (the layout checked it).
const TABS = [
  { key: "verify", label: "Verify" },
  { key: "find", label: "Find email" },
  { key: "database", label: "Database emails" },
  { key: "overview", label: "Overview" },
  { key: "steps", label: "How it works" },
] as const;

export default async function EmailCheckPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!);
  const sp = await searchParams;
  const tab = TABS.some((t) => t.key === one(sp.tab)) ? one(sp.tab) : "verify";
  const msg = one(sp.msg).slice(0, 300), err = one(sp.err).slice(0, 300);

  const [progRes, beatRes, liveJobs, liveRuns, hostRes] = await Promise.all([
    supabase.from("email_check_progress").select("*").maybeSingle(),
    supabase.from("email_checker_heartbeat").select("*").order("last_seen", { ascending: false }).limit(3),
    supabase.from("email_verify_jobs").select("id", { count: "exact", head: true }).in("status", ["queued", "running"]),
    supabase.from("email_check_runs").select("id", { count: "exact", head: true }).in("status", ["queued", "running"]),
    // the mailbox check's paused / blocked mail servers (email_check_10.sql; missing table = nothing shown)
    supabase.from("email_smtp_hosts").select("checker, host, provider, state, reason, last_code, last_text, paused_until, updated_at")
      .neq("state", "ok").order("updated_at", { ascending: false }).limit(20),
  ]);
  const liveCount = (liveJobs.count ?? 0) + (liveRuns.count ?? 0);
  const missing = (e: { message: string } | null) => !!e && /does not exist|schema cache|could not find/i.test(e.message);
  if (missing(progRes.error) || missing(beatRes.error)) {
    const file = missing(progRes.error) ? "email_check_1.sql" : "email_check_2.sql";
    return (
      <main className="space-y-3">
        <h1 className="text-xl font-semibold text-slate-900">Email verifier</h1>
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          The database tables for this page are not there yet. Run <code className="rounded bg-amber-100 px-1">python engine/run_sql.py engine/sql/{file} --apply</code>, then reload.
        </div>
      </main>
    );
  }
  const p = (progRes.data ?? null) as Progress | null;
  const beats = (beatRes.data ?? []) as Beat[];
  const online = !!checkerOnline(beats);
  const hosts = (hostRes.error ? [] : hostRes.data ?? []) as SmtpHost[];

  return (
    <main className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Email verifier</h1>
          <p className="text-sm text-slate-500">
            {p ? <><b className="font-semibold text-slate-700">{n(p.verified)}</b> verified · {n(p.unverified)} unverified · {n(p.risky)} risky · {n(p.invalid)} invalid · {n(p.unknown)} unknown of {n(p.pairs_total)} collected emails</> : "Does every email really exist?"}
          </p>
        </div>
        <CheckerBadge beats={beats} />
      </header>

      <nav className="flex gap-1 border-b border-slate-200" aria-label="Email verifier sections">
        {TABS.map((t) => (
          <Link key={t.key} href={`/admin/emails?tab=${t.key}`} aria-current={tab === t.key ? "page" : undefined}
                className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium transition ${tab === t.key ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-800"}`}>
            {t.label}
            {t.key === "database" && p?.never_checked ? <span className="ml-1.5 rounded-full bg-slate-100 px-1.5 text-[11px] text-slate-600">{n(p.never_checked)} new</span> : null}
            {t.key === "steps" && liveCount > 0 && (
              <span className="ml-1.5 inline-flex items-center gap-1 rounded-full bg-blue-50 px-1.5 text-[11px] font-semibold text-blue-700" title={`${liveCount} check(s) waiting or running`}>
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-blue-500" aria-hidden="true" />live
              </span>
            )}
          </Link>
        ))}
      </nav>

      <IpStatus beats={beats} hosts={hosts} />

      {msg && <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{msg}</div>}
      {err && <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{err}</div>}

      {tab === "verify" && <VerifyTab supabase={supabase} sp={sp} online={online} />}
      {tab === "find" && <FindTab supabase={supabase} sp={sp} online={online} />}
      {tab === "database" && <DatabaseTab supabase={supabase} sp={sp} online={online} />}
      {tab === "overview" && <OverviewTab supabase={supabase} p={p} online={online} />}
      {tab === "steps" && <StepsTab supabase={supabase} sp={sp} online={online} />}
    </main>
  );
}
