"use client";

import Link from "next/link";
import { useMemo, useState, useTransition } from "react";
import { createJob, estimateJob } from "@/app/admin/actions";
import type { Estimate, LocFilter, Selection } from "@/lib/admin";
import KeywordPicker from "@/components/admin/KeywordPicker";
import type { KwItem } from "@/lib/keywords";

const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";

// one row of the view location_keyword_status (Overture per location, Google per location + keyword)
export type LocRow = {
  location_id: number; country: string; state: string; city: string; postcode: string; coord_flag: string;
  overture_status: string; overture_release: string | null; overture_rows: number;
  keyword_id: number; keyword: string; google_status: string; google_done_at: string | null;
  covered_by_city: string | null; covered_km: number | null; listings: number | null;
  kw_google_rows: number; kw_overture_rows: number | null; kw_matched: number; kw_with_email: number; kw_people: number;
};

const badge: Record<string, string> = {
  done: "bg-green-100 text-green-800", "not done": "bg-slate-100 text-slate-600",
  queued: "bg-amber-100 text-amber-800", running: "bg-blue-100 text-blue-800",
  covered: "bg-teal-50 text-teal-800 ring-1 ring-teal-200", failed: "bg-red-100 text-red-800",
};

function Status({ s, extra }: { s: string; extra?: string | null }) {
  return <span className={`rounded px-1.5 py-0.5 text-xs ${badge[s] ?? "bg-slate-100"}`}>{s}{extra ? ` ${extra}` : ""}</span>;
}

export default function LocationsClient({ rows, total, filter, keywordText, keywords }: {
  rows: LocRow[]; total: number; filter: LocFilter; keywordText: string; keywords: KwItem[];
}) {
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [allInFilter, setAllInFilter] = useState(false);
  const [type, setType] = useState<"overture" | "google" | "both">("overture");
  const [keyword, setKeyword] = useState(keywordText);
  const known = useMemo(() => new Set(keywords.map((k) => k.t)), [keywords]); // all keyword texts (lower case)
  const [est, setEst] = useState<Estimate | null>(null);
  const [msg, setMsg] = useState<{ kind: "error" | "ok"; text: string; jobId?: number } | null>(null);
  const [busy, start] = useTransition();

  const selection: Selection = allInFilter ? { filter } : { ids: [...picked] };
  const count = allInFilter ? total : picked.size;
  const pageAll = rows.length > 0 && rows.every((r) => picked.has(r.location_id));
  const filterText = [filter.country || "all countries", filter.state, filter.q && `"${filter.q}"`,
    filter.ov && `Overture ${filter.ov}`, filter.gg && `Google ${filter.gg}`].filter(Boolean).join(" · ");


  function reset() { setEst(null); setMsg(null); }
  function toggle(id: number) {
    setAllInFilter(false); reset();
    setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  }
  function togglePage() {
    setAllInFilter(false); reset();
    setPicked((p) => { const n = new Set(p); rows.forEach((r) => (pageAll ? n.delete(r.location_id) : n.add(r.location_id))); return n; });
  }

  function doEstimate() {
    setMsg(null);
    start(async () => {
      const r = await estimateJob(selection, type, keyword);
      if (r.error) { setEst(null); setMsg({ kind: "error", text: r.error }); } else setEst(r.estimate!);
    });
  }
  function doCreate() {
    if (!est?.ok) return;
    const text = `Create a ${type.toUpperCase()} job for ${count.toLocaleString()} location(s)` +
      (type !== "overture" ? ` with keyword "${est.keyword}"` : "") + `?\n\n` +
      (type !== "overture" ? `Google: ${est.googleTodo} location(s) to search (${est.googleSkipped} already done / covered), ` +
        `about ${est.googleMinLow}-${est.googleMinHigh} min.\n` : "") +
      `Overture: ${est.tilesNeeded} tile(s) to download, about ${est.minutesLow}-${est.minutesHigh} min (ESTIMATE), ` +
      `database ${est.dbSizeMb} -> ~${est.dbAfterMb} MB (limit ${est.limitMb} MB).\n\nThe worker on your PC runs it.`;
    if (!window.confirm(text)) return;
    start(async () => {
      const r = await createJob(selection, type, keyword);
      if (r.error) setMsg({ kind: "error", text: r.error });
      else { setMsg({ kind: "ok", text: `Job ${r.jobId} created (queued).`, jobId: r.jobId }); setEst(null); setPicked(new Set()); setAllInFilter(false); }
    });
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 rounded-lg bg-white p-3 text-sm shadow-sm">
        <span><b>{count.toLocaleString()}</b> selected{allInFilter ? ` (all in this filter: ${filterText})` : ""}</span>
        {total > 0 && !allInFilter && (
          <button onClick={() => { setAllInFilter(true); setPicked(new Set()); reset(); }} className="rounded border border-slate-300 px-2 py-1">
            Select all {total.toLocaleString()} in this filter{filter.state ? ` (${filter.state})` : ""}
          </button>
        )}
        {(count > 0) && <button onClick={() => { setAllInFilter(false); setPicked(new Set()); reset(); }} className="rounded border border-slate-300 px-2 py-1">Clear</button>}
      </div>

      {count > 0 && (
        <section className="space-y-3 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm">
          <h2 className="font-semibold">Run panel</h2>
          <div className="flex flex-wrap items-end gap-4">
            <fieldset className="flex gap-3">
              {(["overture", "google", "both"] as const).map((t) => (
                <label key={t} className="flex items-center gap-1">
                  <input type="radio" name="jobtype" checked={type === t} onChange={() => { setType(t); reset(); }} />
                  {t === "overture" ? "Overture only" : t === "google" ? "Google only" : "Both"}
                </label>
              ))}
            </fieldset>
            <div className="text-xs text-slate-600">Keyword for Google {type === "overture" ? "(not used by Overture)" : "(required)"}
              <span className="mt-1 block">
                <KeywordPicker items={keywords} value={keyword} disabled={type === "overture"} box={box}
                               onChange={(t) => { setKeyword(t); reset(); }} />
              </span>
              {type !== "overture" && keyword.trim() !== "" && !known.has(keyword.trim().toLowerCase()) && (
                <span className="mt-1 block text-amber-700">not in the category list: it will be added as a new keyword</span>
              )}
            </div>
            <button onClick={doEstimate} disabled={busy} className="rounded bg-slate-900 px-3 py-1.5 text-white disabled:opacity-50">
              {busy && !est ? "Working…" : "1. Estimate"}
            </button>
            <button onClick={doCreate} disabled={busy || !est?.ok}
                    title={!est ? "Make the estimate first" : est.ok ? "" : est.reason}
                    className="rounded bg-blue-700 px-3 py-1.5 text-white disabled:cursor-not-allowed disabled:opacity-40">
              2. Create job…
            </button>
          </div>

          {est && (
            <div className="rounded bg-white p-3">
              <p className="mb-2 font-medium">ESTIMATE (an estimate, not a promise; the worker checks the real size again before loading)</p>
              <table className="w-full text-xs">
                <thead className="text-left text-slate-500">
                  <tr><th>Country</th><th>Selected</th><th>Overture done</th><th>Bounding box W, S, E, N</th><th>Tiles needed / already done</th><th>Time (estimate)</th><th>Expected rows</th><th>Expected MB</th></tr>
                </thead>
                <tbody>
                  {est.countries.map((c) => (
                    <tr key={c.country} className="border-t border-slate-100 align-top">
                      <td className="py-1">{c.country}</td>
                      <td>{c.locations.toLocaleString()}</td>
                      <td>{c.overtureDone.toLocaleString()}</td>
                      <td>{c.bbox ? c.bbox.join(", ") : est.type === "google" ? "—" : "nothing to download"}
                        {c.bbox && c.forBbox < c.notDone ? <span className="block text-slate-400">{c.notDone - c.forBbox} flagged point(s) left out</span> : null}</td>
                      <td>{c.tilesNeeded} / {c.tilesAlreadyDone}</td>
                      <td>{c.tilesNeeded ? `${Math.round(c.minutesLow)}-${Math.round(c.minutesHigh)} min` : "—"}</td>
                      <td>{c.expectedRows.toLocaleString()}{c.rowsBasis && <span className="block text-slate-400">{c.rowsBasis}</span>}</td>
                      <td>{c.expectedMb}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="mt-2">
                Total: <b>{est.locations.toLocaleString()}</b> location(s), <b>{est.tilesNeeded}</b> tile(s) to download
                ({est.tilesAlreadyDone} already done), about <b>{est.minutesLow}-{est.minutesHigh} min</b> (estimate).
                Database <b>{est.dbSizeMb} MB → ~{est.dbAfterMb} MB</b> (limit {est.limitMb} MB):{" "}
                {est.ok ? <span className="text-green-700">stays under the limit.</span> : <span className="font-semibold text-red-700">{est.reason}</span>}
              </p>
              {est.google && <p className="mt-1 text-blue-900">{est.google}</p>}
            </div>
          )}
          {msg && (
            <p className={msg.kind === "error" ? "rounded bg-red-100 p-2 text-red-800" : "rounded bg-green-100 p-2 text-green-800"}>
              {msg.text} {msg.jobId && <Link href="/admin/jobs" className="underline">Open the job queue</Link>}
            </p>
          )}
        </section>
      )}

      {rows.length === 0 ? (
        <div className="rounded-lg bg-white p-10 text-center text-slate-500 shadow-sm">No location matches these filters.</div>
      ) : (
        <div className="overflow-x-auto rounded-lg bg-white shadow-sm">
          <table className="w-full text-sm">
            <thead className="bg-slate-100 text-left text-slate-600">
              <tr>
                <th className="px-3 py-2"><input type="checkbox" checked={allInFilter || pageAll} onChange={togglePage} disabled={allInFilter} title="this page" /></th>
                {["Country", "State", "Postcode", "City", "Overture (all categories)", `Google: ${keywordText || "keyword"}`,
                  "Overture rows", "Overture match", "Google rows", "Merged", "People", "With email", "Flag"].map((h) => (
                  <th key={h} className="px-3 py-2 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.location_id} className="border-t border-slate-100 hover:bg-blue-50">
                  <td className="px-3 py-1.5">
                    <input type="checkbox" checked={allInFilter || picked.has(r.location_id)} disabled={allInFilter} onChange={() => toggle(r.location_id)} />
                  </td>
                  <td className="px-3 py-1.5">{r.country}</td>
                  <td className="px-3 py-1.5">{r.state}</td>
                  <td className="px-3 py-1.5">{r.postcode}</td>
                  <td className="px-3 py-1.5">{r.city}</td>
                  <td className="px-3 py-1.5"><Status s={r.overture_status} extra={r.overture_status === "done" ? r.overture_release : null} /></td>
                  <td className="px-3 py-1.5">
                    <Status s={r.google_status} />
                    {r.google_status === "covered" && r.covered_by_city && (
                      <span className="ml-1 text-xs text-slate-500">by {r.covered_by_city} search ({r.covered_km} km)</span>
                    )}
                    {r.google_status === "done" && r.listings != null && (
                      <span className="ml-1 text-xs text-slate-500">{r.listings} listings</span>
                    )}
                  </td>
                  <td className="px-3 py-1.5 text-right">{r.overture_rows.toLocaleString()}</td>
                  <td className="px-3 py-1.5 text-right" title="Overture rows that match this keyword's profile and Google has not found yet">
                    {r.kw_overture_rows == null ? <span className="text-slate-400">–</span> : r.kw_overture_rows.toLocaleString()}
                  </td>
                  <td className="px-3 py-1.5 text-right">{r.kw_google_rows.toLocaleString()}</td>
                  <td className="px-3 py-1.5 text-right">{r.kw_matched.toLocaleString()}</td>
                  <td className="px-3 py-1.5 text-right">{r.kw_people.toLocaleString()}</td>
                  <td className="px-3 py-1.5 text-right">{r.kw_with_email.toLocaleString()}</td>
                  <td className="px-3 py-1.5 text-xs text-slate-500">{r.coord_flag}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
