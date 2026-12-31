"use client";

import { useEffect, useState } from "react";
import { PEOPLE_SOURCES } from "@/lib/peopleSources";

// "How to find people": website / LinkedIn / government register (+ which country). Sends one field: source.
// The last choice is kept in this browser, so it stays after the page reloads (a search's own source comes first).

const STORE = "businessenrich.people.source";

const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
const label = "block space-y-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500";

export default function SourcePicker({ initial, onSource }: { initial?: string; onSource?: (key: string) => void }) {
  const start = PEOPLE_SOURCES.find((s) => s.key === initial) ?? PEOPLE_SOURCES[0];
  const [how, setHow] = useState(start.how);
  const registers = PEOPLE_SOURCES.filter((s) => s.how === "register");
  const [register, setRegister] = useState(start.how === "register" ? start.key : registers[0].key);
  const source = how === "register" ? register : how;
  const [loaded, setLoaded] = useState(!!initial);
  // no search open: the source chosen last time in this browser
  useEffect(() => {
    if (initial) return;
    const saved = PEOPLE_SOURCES.find((x) => x.key === localStorage.getItem(STORE));
    if (saved) {
      setHow(saved.how);
      if (saved.how === "register") setRegister(saved.key);
    }
    setLoaded(true);
  }, [initial]);
  useEffect(() => {
    onSource?.(source);
    if (loaded) localStorage.setItem(STORE, source);
  }, [source, onSource, loaded]);
  const s = PEOPLE_SOURCES.find((x) => x.key === source)!;
  return (
    <div className="space-y-3">
      <input type="hidden" name="source" value={source} />
      <label className={label}><span>How to find people</span>
        <select value={how} onChange={(e) => setHow(e.target.value as typeof how)} className={field}>
          <option value="website">Company website (team / about pages)</option>
          <option value="linkedin">LinkedIn company page (your PC)</option>
          <option value="register">Government register of its country</option>
        </select>
      </label>
      {how === "register" && (
        <label className={label}><span>Country</span>
          <select value={register} onChange={(e) => setRegister(e.target.value)} className={field}>
            {registers.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
          </select>
        </label>
      )}
      <p className="text-xs text-slate-500">
        Gives {s.gives}.{" "}
        {s.runsOn === "pc"
          ? <>Runs on your PC: in the engine folder <code className="rounded bg-slate-100 px-1">../.venv/Scripts/python.exe people_find.py --linkedin</code></>
          : "Runs on the server by itself."}
        {s.needs && <> Needs <code className="rounded bg-slate-100 px-1">{s.needs}</code> in engine/.env.</>}
      </p>
    </div>
  );
}
