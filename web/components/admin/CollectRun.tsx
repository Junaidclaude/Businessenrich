"use client";

import Link from "next/link";
import { useMemo, useState, useTransition } from "react";
import { createJob, estimateJob } from "@/app/admin/actions";
import type { Estimate, JobType, Selection as JobSelection } from "@/lib/admin";
import { areaName, barW, fmt, type PlaceCount, type Selection } from "@/lib/collect";

// "Run on your PC": the engine job panel (it replaces the old Coverage page). One area (a state / region) or the
// ticked suburbs; Overture, Google (one ticked keyword) or both. Estimate first, then create the job; the worker on
// the PC runs it. The same server actions as before do the checks (size limit, 20,000 locations per job).

type Area = { key: string; country: string; state: string; locations: number; done: number; left: number };

export default function CollectRun({ placeCounts, release, sel, kwNames }: {
  placeCounts: PlaceCount[]; release: string | null; sel: Selection; kwNames: Record<string, string>;
}) {
  const [type, setType] = useState<JobType>("overture");
  const [busy, start] = useTransition();
  const [est, setEst] = useState<Estimate | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string; jobId?: number } | null>(null);

  const ov = useMemo(() => placeCounts.reduce((a, p) => ({
    locs: a.locs + p.locations, done: a.done + p.overture_done, rows: a.rows + Number(p.overture_rows), active: a.active + p.overture_active,
  }), { locs: 0, done: 0, rows: 0, active: 0 }), [placeCounts]);

  // Overture: started areas first (finish what is half done), then the biggest; finished areas last
  const areas: Area[] = useMemo(() => placeCounts
    .map((p) => ({ key: `${p.country}|${p.state}`, country: p.country, state: p.state, locations: p.locations,
      done: p.overture_done, left: Math.max(0, p.locations - p.overture_done - p.overture_active) }))
    .sort((a, b) => Number(b.left > 0) - Number(a.left > 0) || Number(b.done > 0) - Number(a.done > 0)
      || b.left - a.left || a.key.localeCompare(b.key)), [placeCounts]);
  const next = areas.find((a) => a.left > 0) ?? null;

  const tickedState = sel.states.find((s) => s.includes("|"));
  const [area, setArea] = useState<string>(sel.locIds.length ? "ticked" : tickedState ?? next?.key ?? areas[0]?.key ?? "");
  const oneKw = sel.ids.length === 1 && !sel.cats.length && !sel.subs.length ? kwNames[String(sel.ids[0])] ?? "" : "";
  const needKw = type !== "overture";
  const a = areas.find((x) => x.key === area);

  function selection(): JobSelection {
    if (area === "ticked") return { ids: sel.locIds };
    const [country, state] = area.split("|");
    return { filter: { country, state, q: "", ov: type === "overture" ? "not done" : "", gg: "", kw: "" } };
  }
  function check() {
    setMsg(null); setEst(null);
    start(async () => {
      const r = await estimateJob(selection(), type, needKw ? oneKw : "");
      if (r.error) setMsg({ ok: false, text: r.error }); else setEst(r.estimate ?? null);
    });
  }
  function create() {
    if (!est?.ok) return;
    const where = area === "ticked" ? `${sel.locIds.length} ticked place(s)` : a ? areaName(a.country, a.state) : area;
    if (!window.confirm(`Create a ${type.toUpperCase()} job for ${where}${needKw ? ` with keyword "${est.keyword}"` : ""}?\n\n` +
      `${est.tilesNeeded} Overture tile(s), about ${est.minutesLow}-${est.minutesHigh} min (estimate)` +
      `${needKw ? `\nGoogle: ${fmt(est.googleTodo)} place(s) to search` : ""}\nDatabase ${est.dbSizeMb} -> ~${est.dbAfterMb} MB ` +
      `(limit ${est.limitMb} MB).\n\nThe worker on your PC runs it.`)) return;
    start(async () => {
      const r = await createJob(selection(), type, needKw ? oneKw : "");
      if (r.error) setMsg({ ok: false, text: r.error });
      else { setMsg({ ok: true, text: `Job ${r.jobId} created (queued).`, jobId: r.jobId }); setEst(null); }
    });
  }

  const box = "h-10 rounded-lg border border-slate-300 bg-white px-2 text-sm";
  return (
    <section className="flex min-w-0 flex-[1_1_520px] flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold">Run on your PC</h2>
          <p className="text-xs text-slate-600">Creates a job for the engine (worker) on your PC · <Link href="/admin/jobs" className="text-blue-700 underline">see jobs</Link></p>
        </div>
        <span className="rounded-full bg-orange-50 px-3 py-1 text-xs font-semibold text-orange-800">
          Overture {fmt(ov.done)} of {fmt(ov.locs)} places
        </span>
      </div>

      <div className="flex h-2 overflow-hidden rounded bg-slate-200" title={`${fmt(ov.done)} of ${fmt(ov.locs)} places have Overture`}>
        <div className="bg-orange-600 transition-[width] duration-500" style={{ width: barW(ov.done, ov.locs) }} />
      </div>
      <p className="text-xs text-slate-600">
        {fmt(ov.rows)} businesses from Overture{release ? <> · latest release <b>{release}</b></> : null}
        {ov.active > 0 && <> · <b className="text-blue-800">{fmt(ov.active)} place(s) downloading now</b></>}
        {next && <> · next: <b className="text-slate-900">{areaName(next.country, next.state)}</b> ({fmt(next.left)} places left)</>}
      </p>

      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-slate-600">What
          <select value={type} onChange={(e) => { setType(e.target.value as JobType); setEst(null); setMsg(null); }} className={`${box} mt-1 block`}>
            <option value="overture">Overture (all categories)</option>
            <option value="google">Google (one keyword)</option>
            <option value="both">Both</option>
          </select>
        </label>
        <label className="min-w-0 flex-1 text-xs text-slate-600">Where
          <select value={area} onChange={(e) => { setArea(e.target.value); setEst(null); setMsg(null); }} className={`${box} mt-1 block w-full`}>
            {sel.locIds.length > 0 && <option value="ticked">Ticked places ({sel.locIds.length})</option>}
            {areas.map((x) => (
              <option key={x.key} value={x.key}>
                {areaName(x.country, x.state)} ({x.country}) · {type === "overture" ? (x.left ? `${fmt(x.left)} without Overture` : "Overture done") : `${fmt(x.locations)} places`}
              </option>
            ))}
          </select>
        </label>
        <button onClick={check} disabled={busy || !area || (needKw && !oneKw)}
          className="h-10 rounded-lg border border-slate-300 px-4 text-sm font-semibold hover:bg-slate-50 disabled:opacity-50">
          {busy && !est ? "Checking…" : "Check estimate"}</button>
      </div>
      {needKw && (
        <p className={`text-xs ${oneKw ? "text-slate-700" : "text-amber-800"}`}>
          {oneKw ? <>Google keyword: <b>{oneKw}</b> (the one ticked keyword)</> : "Tick exactly one keyword in the Keywords list for a Google job."}
        </p>
      )}

      {est && (
        <div className={`rounded-lg p-3 text-sm ${est.ok ? "bg-slate-50" : "bg-amber-50 text-amber-900"}`}>
          {!est.ok ? est.reason : (
            <>
              <div>{fmt(est.locations)} place(s) · Overture: {est.tilesNeeded} tile(s) to download
                {est.tilesAlreadyDone ? `, ${est.tilesAlreadyDone} already done` : ""} · about {est.minutesLow}-{est.minutesHigh} min (estimate)</div>
              {est.google && <div className="mt-1">{est.google}</div>}
              <div className="mt-1 text-slate-600">Database {est.dbSizeMb} MB → about {est.dbAfterMb} MB (limit {est.limitMb} MB)</div>
              <button onClick={create} disabled={busy} className="mt-2 h-10 rounded-lg bg-slate-900 px-4 font-semibold text-white hover:bg-slate-700 disabled:opacity-50">
                {busy ? "Creating…" : "Create job"}</button>
            </>
          )}
        </div>
      )}
      {msg && (
        <div role={msg.ok ? "status" : "alert"} className={`rounded-lg p-2 text-sm ${msg.ok ? "bg-green-50 text-green-800" : "bg-red-50 text-red-700"}`}>
          {msg.text} {msg.jobId ? <Link href="/admin/jobs" className="underline">open Jobs</Link> : null}
        </div>
      )}
    </section>
  );
}
