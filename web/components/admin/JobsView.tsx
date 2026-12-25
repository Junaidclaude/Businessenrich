// The Jobs page view (data comes from app/admin/jobs/page.tsx). Server component; the buttons and times are client parts.
import Link from "next/link";
import { Fragment } from "react";
import AutoRefresh from "@/components/admin/AutoRefresh";
import { JobButton, LocalTime } from "@/components/admin/JobControls";
import { setJobStatus } from "@/app/admin/actions";

export type Job = {
  id: number; type: string; keyword_text: string; status: string; locations_total: number; locations_done: number;
  locations_failed: number; tiles_total: number; tiles_done: number; rows_loaded: number;
  db_size_mb_before: number | null; db_size_mb_after: number | null; progress_text: string; error: string;
  claimed_by: string; created_at: string; started_at: string | null; finished_at: string | null;
};
export type JL = {
  location_id: number; overture_status: string; google_status: string; overture_rows: number; google_rows: number; error: string;
  locations: { country: string; state: string; city: string; postcode: string } | null;
};

// one colour per source, the same as on the Dashboard
const TYPE: Record<string, { label: string; color: string }> = {
  overture: { label: "Overture", color: "#257de0" },
  google: { label: "Google", color: "#00b894" },
  both: { label: "Overture + Google", color: "#f47230" },
};

const STATUS: Record<string, { label: string; dot: string; cls: string }> = {
  queued: { label: "Queued", dot: "bg-amber-500", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
  running: { label: "Running", dot: "bg-blue-500 animate-pulse", cls: "bg-blue-50 text-blue-800 ring-blue-200" },
  paused: { label: "Paused", dot: "bg-violet-500", cls: "bg-violet-50 text-violet-800 ring-violet-200" },
  cancelled: { label: "Cancelled", dot: "bg-slate-400", cls: "bg-slate-50 text-slate-600 ring-slate-200" },
  done: { label: "Done", dot: "bg-emerald-500", cls: "bg-emerald-50 text-emerald-800 ring-emerald-200" },
  failed: { label: "Failed", dot: "bg-red-500", cls: "bg-red-50 text-red-800 ring-red-200" },
  // steps of one location
  pending: { label: "Waiting", dot: "bg-amber-500", cls: "bg-amber-50 text-amber-800 ring-amber-200" },
  already_done: { label: "Already done", dot: "bg-emerald-400", cls: "bg-white text-emerald-700 ring-emerald-200" },
  skip: { label: "Skipped", dot: "bg-slate-300", cls: "bg-white text-slate-500 ring-slate-200" },
  not_implemented: { label: "Not built yet", dot: "bg-slate-300", cls: "bg-white text-slate-500 ring-slate-200" },
};

const ACTIVE = ["queued", "running", "paused"];
const n = (x: number | null | undefined) => (x ?? 0).toLocaleString();
const th = "px-4 py-2.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500";

function Pill({ s }: { s: string }) {
  const st = STATUS[s] ?? { label: s || "—", dot: "bg-slate-300", cls: "bg-white text-slate-600 ring-slate-200" };
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${st.cls}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />{st.label}
    </span>
  );
}

function TypeBadge({ t }: { t: string }) {
  const x = TYPE[t] ?? { label: t, color: "#94a3b8" };
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-slate-600">
      <span className="h-2 w-2 rounded-sm" style={{ background: x.color }} />{x.label}
    </span>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-3xl font-semibold tracking-tight text-slate-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

/** done part in blue, failed part in red, the rest is the light track */
function Progress({ done, failed, total }: { done: number; failed: number; total: number }) {
  const w = (x: number) => `${total ? Math.min(100, (x / total) * 100) : 0}%`;
  return (
    <div className="flex h-1.5 w-full gap-[2px] overflow-hidden rounded-full bg-slate-100" role="img"
         aria-label={`${done} of ${total} done${failed ? `, ${failed} failed` : ""}`}>
      {done > 0 && <div className="h-full rounded-full bg-[#257de0]" style={{ width: w(done) }} />}
      {failed > 0 && <div className="h-full rounded-full bg-red-500" style={{ width: w(failed) }} />}
    </div>
  );
}

function duration(from: string | null, to: string | null) {
  if (!from) return "";
  const s = Math.max(0, Math.round(((to ? new Date(to) : new Date()).getTime() - new Date(from).getTime()) / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min${s % 60 ? ` ${s % 60} s` : ""}`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

function dbGrowth(j: Job) {
  if (j.db_size_mb_before == null || j.db_size_mb_after == null) return null;
  return Math.round((Number(j.db_size_mb_after) - Number(j.db_size_mb_before)) * 10) / 10;
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-sm text-slate-800">{children}</dd>
    </div>
  );
}

export default function JobsView({ jobs, jl, jlError, openId, error, engine }: {
  jobs: Job[]; jl: JL[]; jlError: string; openId: number | null; error: string; engine: React.ReactNode;
}) {
  const count = (s: string) => jobs.filter((j) => j.status === s).length;
  const active = jobs.filter((j) => ACTIVE.includes(j.status)).length;
  const rows = jobs.reduce((a, j) => a + (j.rows_loaded ?? 0), 0);
  const growth = Math.round(jobs.reduce((a, j) => a + (dbGrowth(j) ?? 0), 0) * 10) / 10;
  const activeSub = [["running", count("running")], ["queued", count("queued")], ["paused", count("paused")]]
    .filter(([, v]) => v).map(([k, v]) => `${v} ${k}`).join(" · ");
  const endSub = [["cancelled", count("cancelled")], ["failed", count("failed")]]
    .filter(([, v]) => v).map(([k, v]) => `${v} ${k}`).join(" · ");

  return (
    <main className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Jobs</h1>
          <p className="text-sm text-slate-500">
            The website creates and controls jobs; the worker on your PC (<code className="text-xs">python engine/worker.py</code>)
            does the work. While the engine is offline, queued jobs wait.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {engine}
          <Link href="/admin/collect" className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700">
            New job
          </Link>
        </div>
      </header>

      {error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read jobs: {error}</div>}

      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Active" value={n(active)} sub={activeSub || "nothing running"} />
        <Tile label="Done" value={n(count("done"))} sub={endSub ? `also ${endSub}` : "none cancelled or failed"} />
        <Tile label="Rows loaded" value={n(rows)} sub={`by the last ${jobs.length} jobs`} />
        <Tile label="Database growth" value={`${growth > 0 ? "+" : ""}${growth} MB`} sub="by these jobs" />
      </section>

      {jobs.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <p className="font-medium text-slate-700">No jobs yet</p>
          <p className="mt-1 text-sm text-slate-500">Start one on the Collect page (Run on your PC).</p>
          <Link href="/admin/collect" className="mt-4 inline-block rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white">Open Collect</Link>
        </div>
      ) : (
        <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
            <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Last {jobs.length} jobs
            </h2>
            <AutoRefresh seconds={active ? 10 : 60} />
          </header>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left">
                <tr>
                  <th className={th}>Job</th>
                  <th className={th}>Keyword</th>
                  <th className={th}>Status</th>
                  <th className={`${th} min-w-[220px]`}>Progress</th>
                  <th className={`${th} text-right`}>Rows loaded</th>
                  <th className={`${th} text-right`}>Database</th>
                  <th className={th}>Started</th>
                  <th className={th}><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {jobs.map((j) => {
                  const open = openId === j.id;
                  const g = dbGrowth(j);
                  return (
                    <Fragment key={j.id}>
                      <tr className={`align-top transition-colors ${open ? "bg-blue-50/60" : "hover:bg-slate-50"}`}>
                        <td className="px-4 py-3">
                          <Link href={open ? "/admin/jobs" : `/admin/jobs?job=${j.id}`} scroll={false}
                                className="font-semibold text-slate-900 hover:text-blue-700">#{j.id}</Link>
                          <div className="mt-0.5"><TypeBadge t={j.type} /></div>
                        </td>
                        <td className="px-4 py-3">{j.keyword_text || <span className="text-slate-400">—</span>}</td>
                        <td className="px-4 py-3">
                          <Pill s={j.status} />
                          {j.claimed_by && <div className="mt-1 text-xs text-slate-400">{j.claimed_by}</div>}
                        </td>
                        <td className="px-4 py-3">
                          <Progress done={j.locations_done} failed={j.locations_failed} total={j.locations_total} />
                          <div className="mt-1.5 text-xs text-slate-600">
                            <span className="font-medium tabular-nums text-slate-800">{n(j.locations_done)}</span> of {n(j.locations_total)} locations
                            {j.locations_failed ? <span className="text-red-700"> · {n(j.locations_failed)} failed</span> : null}
                            {j.tiles_total ? <span className="text-slate-400"> · {j.tiles_done}/{j.tiles_total} tiles</span> : null}
                          </div>
                          {j.progress_text && j.progress_text !== "finished" && (
                            <div className="mt-0.5 max-w-xs truncate text-xs text-slate-400" title={j.progress_text}>{j.progress_text}</div>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums">{n(j.rows_loaded)}</td>
                        <td className="px-4 py-3 text-right tabular-nums"
                            title={g == null ? "" : `${j.db_size_mb_before} MB → ${j.db_size_mb_after} MB`}>
                          {g == null ? <span className="text-slate-400">—</span> : `${g > 0 ? "+" : ""}${g} MB`}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-slate-700">
                          <LocalTime iso={j.started_at ?? j.created_at} />
                          <div className="text-xs text-slate-400">
                            {j.started_at
                              ? (j.finished_at ? `took ${duration(j.started_at, j.finished_at)}`
                                               : ACTIVE.includes(j.status) ? `running ${duration(j.started_at, null)}` : "")
                              : "not started"}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1.5">
                            {(j.status === "queued" || j.status === "running") &&
                              <JobButton action={setJobStatus} id={j.id} status="paused" label="Pause" />}
                            {j.status === "paused" &&
                              <JobButton action={setJobStatus} id={j.id} status="queued" label="Resume" tone="good" />}
                            {ACTIVE.includes(j.status) &&
                              <JobButton action={setJobStatus} id={j.id} status="cancelled" label="Cancel" tone="danger"
                                         confirmText={`Cancel job #${j.id}? A cancelled job cannot be resumed.`} />}
                            <Link href={open ? "/admin/jobs" : `/admin/jobs?job=${j.id}`} scroll={false}
                                  className="whitespace-nowrap rounded-md px-2 py-1 text-xs font-medium text-blue-700 hover:bg-blue-50">
                              {open ? "Hide" : "Details"}
                            </Link>
                          </div>
                        </td>
                      </tr>

                      {j.error && (
                        <tr className={open ? "bg-blue-50/60" : ""}>
                          <td colSpan={8} className="px-4 pb-3 pt-0">
                            <div className="whitespace-pre-wrap rounded-lg border border-red-200 bg-red-50 px-3 py-2 font-mono text-xs text-red-800">
                              {j.error}
                            </div>
                          </td>
                        </tr>
                      )}

                      {open && (
                        <tr className="bg-blue-50/60">
                          <td colSpan={8} className="px-4 pb-4 pt-1">
                            <div className="rounded-lg border border-slate-200 bg-white">
                              <dl className="grid grid-cols-2 gap-4 border-b border-slate-100 p-4 md:grid-cols-4">
                                <Fact label="Created"><LocalTime iso={j.created_at} /></Fact>
                                <Fact label="Started"><LocalTime iso={j.started_at} /></Fact>
                                <Fact label="Finished"><LocalTime iso={j.finished_at} /></Fact>
                                <Fact label="Duration">{j.started_at ? duration(j.started_at, j.finished_at) : "—"}</Fact>
                                <Fact label="Worker">{j.claimed_by || "—"}</Fact>
                                <Fact label="Tiles">{j.tiles_total ? `${j.tiles_done} of ${j.tiles_total}` : "—"}</Fact>
                                <Fact label="Database">
                                  {g == null ? "—" : `${j.db_size_mb_before} → ${j.db_size_mb_after} MB`}
                                </Fact>
                                <Fact label="Rows loaded">{n(j.rows_loaded)}</Fact>
                              </dl>
                              <div className="flex items-center justify-between px-4 pt-3">
                                <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                                  Locations {jl.length >= 500 ? "(first 500)" : `(${jl.length})`}
                                </h3>
                              </div>
                              {jlError ? <p className="p-4 text-sm text-red-700">{jlError}</p> : jl.length === 0 ? (
                                <p className="p-4 text-sm text-slate-500">No locations recorded for this job.</p>
                              ) : (
                                <div className="overflow-x-auto p-2">
                                  <table className="w-full text-sm">
                                    <thead className="text-left">
                                      <tr className="border-b border-slate-100">
                                        <th className="px-2 py-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Place</th>
                                        <th className="px-2 py-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Overture</th>
                                        <th className="px-2 py-2 text-right text-[11px] font-semibold uppercase tracking-wide text-slate-500">Rows</th>
                                        <th className="px-2 py-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Google</th>
                                        <th className="px-2 py-2 text-right text-[11px] font-semibold uppercase tracking-wide text-slate-500">Rows</th>
                                        <th className="px-2 py-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Note</th>
                                      </tr>
                                    </thead>
                                    <tbody className="divide-y divide-slate-50">
                                      {jl.map((r) => (
                                        <tr key={r.location_id}>
                                          <td className="px-2 py-1.5">
                                            {r.locations ? (
                                              <>
                                                <span className="font-medium text-slate-800">{r.locations.postcode} {r.locations.city}</span>
                                                <span className="text-slate-400"> · {r.locations.state} · {r.locations.country}</span>
                                              </>
                                            ) : <span className="text-slate-500">location {r.location_id}</span>}
                                          </td>
                                          <td className="px-2 py-1.5"><Pill s={r.overture_status} /></td>
                                          <td className="px-2 py-1.5 text-right tabular-nums">{n(r.overture_rows)}</td>
                                          <td className="px-2 py-1.5"><Pill s={r.google_status} /></td>
                                          <td className="px-2 py-1.5 text-right tabular-nums">{n(r.google_rows)}</td>
                                          <td className="px-2 py-1.5 text-xs text-red-700">{r.error}</td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                </div>
                              )}
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  );
}
