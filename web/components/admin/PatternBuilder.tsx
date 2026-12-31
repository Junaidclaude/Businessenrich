"use client";

import { useState } from "react";
import { KNOWN_RULES, MAX_PARTS, PATTERN_KEYS, type Part, type SavedFormat, cleanPattern, describePattern, makeLocal, nameParts, partKey, patternOf } from "@/lib/emailFinder";

// An address format, made one of three ways: by choosing its parts (which name, all of it or letters from its start
// or end, how many, and the separator between parts), from the known rules (the formats saved for companies in
// Company email formats first, then rarer ones; what is in the list already is not offered), or read from an address you know
// and its owner's name. The address it makes for the example name is shown as you choose. Used by the Find email
// combinations (FindCombos) and Company email formats (FormatField).

type Mode = "parts" | "known" | "address";
type Row = { part: Part; sep: string };            // sep = the separator before this part ('' for the first)

const SEPS = [{ key: "", label: "nothing" }, { key: ".", label: ". dot" }, { key: "_", label: "_ underscore" }, { key: "-", label: "- dash" }];
const START: Row[] = [{ part: { name: "f", end: false, n: 0 }, sep: "" }, { part: { name: "l", end: false, n: 0 }, sep: "." }];

export default function PatternBuilder({ first = "jane", last = "smith", action = "Add", modes = ["parts", "known", "address"],
                                        saved = [], exclude = [], onPick }: {
  first?: string; last?: string; action?: string; modes?: Mode[]; saved?: SavedFormat[]; exclude?: string[];
  onPick: (key: string) => void;
}) {
  const [mode, setMode] = useState<Mode>(modes[0]);
  const [rows, setRows] = useState<Row[]>(START);
  const [ex, setEx] = useState<[string, string]>([first, last]);
  const [known, setKnown] = useState("");
  const [addr, setAddr] = useState({ email: "", first: "", last: "" });

  const f = nameParts(ex[0]).join("") || "jane", l = nameParts(ex[1]).join("") || "smith";
  const fromRows = cleanPattern(rows.map((r, i) => (i ? r.sep : "") + partKey(r.part)).join(""));
  const local0 = addr.email.trim().toLowerCase().split("@")[0];
  const fromAddr = local0 && nameParts(addr.first).length ? patternOf(local0, addr.first, addr.last) : "";
  const key = mode === "parts" ? fromRows : mode === "known" ? known : fromAddr;
  const exF = mode === "address" ? nameParts(addr.first).join("") || f : f;
  const exL = mode === "address" ? nameParts(addr.last).join("") || l : l;
  const local = key ? makeLocal(key, exF, exL) : "";

  // the saved formats, one per format (the companies that use it), verified ones first
  const byPattern = new Map<string, { pattern: string; domains: string[]; verified: boolean }>();
  for (const s of saved) {
    const o = byPattern.get(s.pattern) ?? { pattern: s.pattern, domains: [], verified: false };
    o.domains.push(s.domain);
    o.verified ||= s.verified;
    byPattern.set(s.pattern, o);
  }
  const ours = [...byPattern.values()].sort((a, b) => Number(b.verified) - Number(a.verified));
  const others = KNOWN_RULES.filter((k) => !PATTERN_KEYS.includes(k) && !byPattern.has(k) && !exclude.includes(k));

  const set = (i: number, change: Partial<Part> | { sep: string }) =>
    setRows(rows.map((r, k) => (k !== i ? r : "sep" in change ? { ...r, sep: change.sep } : { ...r, part: { ...r.part, ...change } })));
  const sel = "rounded-md border border-slate-200 bg-white px-1.5 py-1 text-xs text-slate-700";
  const box = "rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none";
  const tab = (m: Mode, text: string) => modes.includes(m) && (
    <button key={m} type="button" onClick={() => setMode(m)}
            className={`rounded-md px-2 py-1 text-xs font-medium ${mode === m ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"}`}>
      {text}
    </button>
  );

  return (
    <div className="space-y-2 text-xs normal-case tracking-normal">
      {modes.length > 1 && (
        <div className="flex gap-1 rounded-lg bg-slate-100 p-0.5">
          {tab("parts", "Choose parts")}{tab("known", "Known rules")}{tab("address", "From an address")}
        </div>
      )}

      {mode === "parts" && (
        <div className="space-y-1.5">
          {rows.map((r, i) => (
            <div key={i} className="space-y-1.5">
              {i > 0 && (
                <select value={r.sep} onChange={(e) => set(i, { sep: e.target.value })} className={`${sel} ml-6`} aria-label="separator">
                  {SEPS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
                </select>
              )}
              <div className="flex flex-wrap items-center gap-1">
                <span className="w-5 text-right text-slate-400">{i + 1}</span>
                <select value={r.part.name} onChange={(e) => set(i, { name: e.target.value as "f" | "l" })} className={sel} aria-label="name">
                  <option value="f">first name</option>
                  <option value="l">last name</option>
                </select>
                <select value={!r.part.n ? "all" : r.part.end ? "end" : "start"} className={sel} aria-label="which letters"
                        onChange={(e) => set(i, e.target.value === "all" ? { n: 0, end: false } : { end: e.target.value === "end", n: r.part.n || 2 })}>
                  <option value="all">all of it</option>
                  <option value="start">letters from the start</option>
                  <option value="end">letters from the end</option>
                </select>
                {r.part.n > 0 && (
                  <input type="number" min={1} max={20} value={r.part.n} aria-label="how many letters" className={`${box} w-14`}
                         onChange={(e) => set(i, { n: Math.max(1, Math.min(20, Number(e.target.value) || 1)) })} />
                )}
                {rows.length > 1 && (
                  <button type="button" title="remove this part" onClick={() => setRows(rows.filter((_, k) => k !== i).map((x, k) => (k ? x : { ...x, sep: "" })))}
                          className="px-1 text-slate-400 hover:text-rose-600">×</button>
                )}
              </div>
            </div>
          ))}
          {rows.length < MAX_PARTS && (
            <button type="button" onClick={() => setRows([...rows, { part: { name: "l", end: false, n: 1 }, sep: "" }])}
                    className="ml-6 text-indigo-700 hover:underline">+ add a part</button>
          )}
          <div className="flex items-center gap-1 pt-1 text-slate-500">
            <span>Example name</span>
            <input value={ex[0]} onChange={(e) => setEx([e.target.value, ex[1]])} className={`${box} w-24`} aria-label="example first name" />
            <input value={ex[1]} onChange={(e) => setEx([ex[0], e.target.value])} className={`${box} w-28`} aria-label="example last name" />
          </div>
        </div>
      )}

      {mode === "known" && (
        <select value={known} onChange={(e) => setKnown(e.target.value)} className={`${sel} w-full`} aria-label="known rule">
          <option value="">Choose a rule…</option>
          <optgroup label="Your company formats">
            {ours.length === 0 && <option disabled>none saved yet (Company email formats)</option>}
            {ours.map((o) => (
              <option key={o.pattern} value={o.pattern} disabled={exclude.includes(o.pattern)}>
                {makeLocal(o.pattern, f, l)}@ · {o.domains.join(", ")}{o.verified ? " · verified" : ""}{exclude.includes(o.pattern) ? " · in the list" : ""}
              </option>
            ))}
          </optgroup>
          <optgroup label="Other rules">
            {others.map((k) => <option key={k} value={k}>{makeLocal(k, f, l)}@ · {describePattern(k)}</option>)}
          </optgroup>
        </select>
      )}

      {mode === "address" && (
        <div className="space-y-1">
          <input value={addr.email} onChange={(e) => setAddr({ ...addr, email: e.target.value })} className={`${box} w-full`}
                 placeholder="an address you know: j.smith@company.com" autoComplete="off" />
          <div className="flex gap-1">
            <input value={addr.first} onChange={(e) => setAddr({ ...addr, first: e.target.value })} className={`${box} w-full`} placeholder="its owner's first name" autoComplete="off" />
            <input value={addr.last} onChange={(e) => setAddr({ ...addr, last: e.target.value })} className={`${box} w-full`} placeholder="last name" autoComplete="off" />
          </div>
          {local0 && nameParts(addr.first).length > 0 && !fromAddr && (
            <p className="text-rose-600">This address cannot be made from that name. Check the name, or choose the parts.</p>
          )}
        </div>
      )}

      <div className="flex items-center justify-between gap-2 border-t border-slate-200 pt-2">
        <span className="min-w-0 truncate">
          {key ? <><span className="font-mono text-slate-800">{local}@</span> <span className="text-slate-500">{describePattern(key)}</span></>
               : <span className="text-slate-400">nothing chosen yet</span>}
        </span>
        <button type="button" disabled={!key} onClick={() => key && onPick(key)}
                className="shrink-0 rounded-md bg-slate-800 px-2.5 py-1 font-semibold text-white hover:bg-slate-900 disabled:opacity-40">
          {action}
        </button>
      </div>
    </div>
  );
}
