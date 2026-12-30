"use client";

import { useState } from "react";
import { PEOPLE_SOURCES } from "@/lib/peopleSources";

// "How to find people": website / LinkedIn / government register (+ which country). Sends one field: source.

const field = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
const label = "block space-y-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500";

export default function SourcePicker({ initial = "website" }: { initial?: string }) {
  const start = PEOPLE_SOURCES.find((s) => s.key === initial) ?? PEOPLE_SOURCES[0];
  const [how, setHow] = useState(start.how);
  const registers = PEOPLE_SOURCES.filter((s) => s.how === "register");
  const [register, setRegister] = useState(start.how === "register" ? start.key : registers[0].key);
  const source = how === "register" ? register : how;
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
      {how === "linkedin" && (
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" name="lionly" value="1" defaultChecked /> Only companies whose LinkedIn page is known</label>
      )}
      <p className="text-xs text-slate-500">
        Gives {s.gives}.{" "}
        {s.runsOn === "pc"
          ? <>Runs on your PC: <code className="rounded bg-slate-100 px-1">python engine/people_find.py --linkedin</code></>
          : "Runs on the server by itself."}
        {s.needs && <> Needs <code className="rounded bg-slate-100 px-1">{s.needs}</code> in engine/.env.</>}
      </p>
    </div>
  );
}
