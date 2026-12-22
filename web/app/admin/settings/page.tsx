import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { saveSettings } from "../manage-actions";

export const dynamic = "force-dynamic";

type S = Record<string, number | string | null>;

const GROUPS: { title: string; text: string; fields: { key: string; label: string; help: string; step: string; min: number; max: number }[] }[] = [
  { title: "Safety", text: "The engine refuses any load that would take the database above this size.", fields: [
    { key: "size_limit_mb", label: "Database size limit (MB)", help: "max 400", step: "1", min: 1, max: 400 },
  ] },
  { title: "Google search", text: "Used by the worker for every Google job (each location × keyword).", fields: [
    { key: "google_radius_km", label: "Search radius (km)", help: "results farther than this from the location are dropped", step: "0.5", min: 1, max: 20 },
    { key: "google_zoom", label: "Map zoom", help: "10 (wide) – 17 (close); 13 = about a suburb", step: "1", min: 10, max: 17 },
    { key: "cover_km", label: "Cover radius (km)", help: "nearby locations within this distance are marked 'covered' and not searched again", step: "0.5", min: 0, max: 20 },
  ] },
  { title: "Overture download", text: "How a selection is cut into download tiles.", fields: [
    { key: "max_tile_w", label: "Max tile width (°)", help: "0.1 – 10", step: "0.1", min: 0.1, max: 10 },
    { key: "max_tile_h", label: "Max tile height (°)", help: "0.1 – 10", step: "0.1", min: 0.1, max: 10 },
    { key: "margin_deg", label: "Margin around the area (°)", help: "0 – 2", step: "0.05", min: 0, max: 2 },
  ] },
  { title: "Worker", text: "The worker on your PC checks for new jobs this often.", fields: [
    { key: "poll_seconds", label: "Check for jobs every (s)", help: "5 – 600", step: "1", min: 5, max: 600 },
  ] },
];

export default async function Settings({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const msg = typeof sp.msg === "string" ? sp.msg.slice(0, 300) : "";
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the admin layout already checked login + admin
  const [setRes, sizeRes] = await Promise.all([
    supabase.from("engine_settings").select("*").eq("id", 1).maybeSingle(),
    supabase.rpc("engine_db_size_mb"),
  ]);
  const s = (setRes.data ?? {}) as S;
  const box = "w-32 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";

  return (
    <main className="max-w-3xl space-y-4">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-slate-500">
          Engine settings (stored in the database, read by the worker). Database now: <b>{sizeRes.data != null ? `${Number(sizeRes.data).toFixed(1)} MB` : "?"}</b>
          {s.updated_at ? <> · last saved {new Date(String(s.updated_at)).toLocaleString("en-AU")}</> : null}
        </p>
      </header>
      {msg && <div className={`rounded-lg p-3 text-sm ${msg === "saved" ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700"}`}>{msg}</div>}
      {setRes.error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read the settings: {setRes.error.message}</div>}

      <form action={saveSettings} className="space-y-4">
        {GROUPS.map((g) => (
          <section key={g.title} className="rounded-xl border border-slate-200 bg-white shadow-sm">
            <header className="border-b border-slate-100 px-4 py-2.5">
              <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{g.title}</h2>
              <p className="text-xs text-slate-400">{g.text}</p>
            </header>
            <div className="divide-y divide-slate-100">
              {g.fields.map((f) => (
                <label key={f.key} className="flex items-center gap-4 px-4 py-3">
                  <span className="flex-1">
                    <span className="block text-sm font-medium text-slate-800">{f.label}</span>
                    <span className="block text-xs text-slate-400">{f.help}</span>
                  </span>
                  <input type="number" name={f.key} defaultValue={s[f.key] == null ? "" : String(s[f.key])}
                         step={f.step} min={f.min} max={f.max} required className={box} />
                </label>
              ))}
            </div>
          </section>
        ))}
        <div className="flex justify-end">
          <button className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700">Save settings</button>
        </div>
      </form>
    </main>
  );
}
