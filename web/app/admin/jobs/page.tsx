import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import EngineBadge from "@/components/admin/EngineBadge";
import AutoRefresh from "@/components/admin/AutoRefresh";
import { setJobStatus } from "../actions";

export const dynamic = "force-dynamic";

type Job = {
  id: number; type: string; keyword_text: string; status: string; locations_total: number; locations_done: number;
  locations_failed: number; tiles_total: number; tiles_done: number; rows_loaded: number;
  db_size_mb_before: number | null; db_size_mb_after: number | null; progress_text: string; error: string;
  claimed_by: string; created_at: string; started_at: string | null; finished_at: string | null;
};
type JL = {
  location_id: number; overture_status: string; google_status: string; overture_rows: number; google_rows: number; error: string;
  locations: { country: string; state: string; city: string; postcode: string } | null;
};

const color: Record<string, string> = {
  queued: "bg-amber-100 text-amber-800", running: "bg-blue-100 text-blue-800", paused: "bg-purple-100 text-purple-800",
  cancelled: "bg-slate-200 text-slate-700", done: "bg-green-100 text-green-800", failed: "bg-red-100 text-red-800",
  pending: "bg-amber-100 text-amber-800", already_done: "bg-green-50 text-green-700", skip: "text-slate-400",
  not_implemented: "bg-slate-100 text-slate-600",
};
const Pill = ({ s }: { s: string }) => <span className={`rounded px-1.5 py-0.5 text-xs ${color[s] ?? "bg-slate-100"}`}>{s}</span>;
const t = (s: string | null) => (s ? new Date(s).toLocaleString() : "—");

function Btn({ id, status, label, cls }: { id: number; status: string; label: string; cls: string }) {
  return (
    <form action={setJobStatus}>
      <input type="hidden" name="id" value={id} />
      <input type="hidden" name="status" value={status} />
      <button className={`rounded px-2 py-0.5 text-xs ${cls}`}>{label}</button>
    </form>
  );
}

export default async function AdminJobs({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin
  const sp = await searchParams;
  const openId = Number(Array.isArray(sp.job) ? sp.job[0] : sp.job) || null;

  const { data, error } = await supabase.from("jobs").select("*").order("id", { ascending: false }).limit(50);
  const jobs = (data ?? []) as Job[];
  let jl: JL[] = [];
  let jlError = "";
  if (openId) {
    const r = await supabase.from("job_locations")
      .select("location_id, overture_status, google_status, overture_rows, google_rows, error, locations(country, state, city, postcode)")
      .eq("job_id", openId).order("location_id").limit(500);
    jl = (r.data ?? []) as unknown as JL[];
    jlError = r.error?.message ?? "";
  }

  return (
    <main className="space-y-3">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Jobs</h1>
          <AutoRefresh seconds={10} />
        </div>
        <EngineBadge supabase={supabase} />
      </header>
      <p className="text-xs text-slate-500">
        The website only creates jobs and pauses / cancels / resumes them. The worker on your PC (<code>python engine/worker.py</code>)
        does the work. If the engine is offline, queued jobs simply wait.
      </p>
      {error && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read jobs: {error.message}</div>}

      {jobs.length === 0 ? (
        <div className="rounded-lg bg-white p-10 text-center text-slate-500 shadow-sm">
          No jobs yet. Start one on the <Link href="/admin/collect" className="text-blue-700 underline">Collect</Link> page (Run on your PC).
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-100 text-left text-slate-600">
              <tr>{["Job", "Type", "Keyword", "Status", "Progress", "Tiles", "Rows loaded", "Database MB", "Times", "Actions"].map((h) =>
                <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.id} className={`border-t border-slate-100 align-top ${openId === j.id ? "bg-blue-50" : ""}`}>
                  <td className="px-3 py-2"><Link href={`/admin/jobs?job=${j.id}`} className="text-blue-700 underline">#{j.id}</Link></td>
                  <td className="px-3 py-2">{j.type}</td>
                  <td className="px-3 py-2">{j.keyword_text || "—"}</td>
                  <td className="px-3 py-2"><Pill s={j.status} />{j.claimed_by && <div className="text-xs text-slate-400">{j.claimed_by}</div>}</td>
                  <td className="px-3 py-2">
                    <b>{j.locations_done}</b> of {j.locations_total} locations{j.locations_failed ? <span className="text-red-700"> · {j.locations_failed} failed</span> : null}
                    {j.progress_text && <div className="text-xs text-slate-500">{j.progress_text}</div>}
                    {j.error && <div className="mt-1 max-w-md whitespace-pre-wrap rounded bg-red-50 p-1 text-xs text-red-700">{j.error}</div>}
                  </td>
                  <td className="px-3 py-2">{j.tiles_done} / {j.tiles_total}</td>
                  <td className="px-3 py-2">{j.rows_loaded.toLocaleString()}</td>
                  <td className="px-3 py-2 text-xs">{j.db_size_mb_before ?? "—"} → {j.db_size_mb_after ?? "—"}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">created {t(j.created_at)}<br />started {t(j.started_at)}<br />finished {t(j.finished_at)}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      {(j.status === "queued" || j.status === "running") && <Btn id={j.id} status="paused" label="Pause" cls="bg-purple-100" />}
                      {j.status === "paused" && <Btn id={j.id} status="queued" label="Resume" cls="bg-green-100" />}
                      {["queued", "running", "paused"].includes(j.status) && <Btn id={j.id} status="cancelled" label="Cancel" cls="bg-red-100" />}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {openId && (
        <section className="rounded-lg bg-white p-3 shadow-sm">
          <h2 className="mb-2 font-semibold">Locations of job #{openId} {jl.length >= 500 ? "(first 500)" : `(${jl.length})`}
            <Link href="/admin/jobs" className="ml-3 text-sm font-normal text-slate-500 underline">close</Link></h2>
          {jlError ? <p className="text-sm text-red-700">{jlError}</p> : (
            <table className="w-full text-sm">
              <thead className="text-left text-slate-500"><tr><th>Location</th><th>Overture</th><th>Overture rows</th><th>Google</th><th>Google rows</th><th>Error</th></tr></thead>
              <tbody>
                {jl.map((r) => (
                  <tr key={r.location_id} className="border-t border-slate-100">
                    <td className="py-1">{r.locations ? `${r.locations.country} · ${r.locations.state} · ${r.locations.postcode} ${r.locations.city}` : r.location_id}</td>
                    <td><Pill s={r.overture_status} /></td>
                    <td>{r.overture_rows.toLocaleString()}</td>
                    <td><Pill s={r.google_status} /></td>
                    <td>{(r.google_rows ?? 0).toLocaleString()}</td>
                    <td className="text-xs text-red-700">{r.error}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </main>
  );
}
