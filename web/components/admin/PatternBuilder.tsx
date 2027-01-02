"use client";

import { useState } from "react";
import {
  EXAMPLE_EXTRA, KNOWN_RULES, MAX_PARTS, PATTERN_KEYS, type NameKey, type Part, type SavedFormat, cleanPattern, describePattern,
  makeLocal, nameParts, partKey,
} from "@/lib/emailFinder";

// An address format, made two ways: by choosing its parts (first / middle / last name: all of it, letters from its
// start or end, or letters X to Y; the birth date; a fixed text; and the separator between parts), or from the known
// rules (the formats saved for companies in Company email formats first, then rarer ones; what is in the list already
// is not offered). The address it makes for the example person is shown as you choose. The helper of the typed format
// box in the Find email combinations (FindCombos) and Company email formats (FormatField).

type Mode = "parts" | "known";
type Kind = NameKey | "yyyy" | "yy" | "mm" | "dd" | "text";
type How = "all" | "start" | "end" | "range";
/** a = how many letters (start / end) or the first letter (range), b = the last letter (range); sep = the separator
 *  before this part ('' for the first) */
type Row = { kind: Kind; how: How; a: number; b: number; text: string; sep: string };

const KINDS: { key: Kind; label: string }[] = [
  { key: "f", label: "first name" }, { key: "m", label: "middle name" }, { key: "l", label: "last name" },
  { key: "yyyy", label: "birth year (1985)" }, { key: "yy", label: "birth year (85)" }, { key: "mm", label: "birth month (07)" },
  { key: "dd", label: "birth day (04)" }, { key: "text", label: "fixed text" },
];
const SEPS = [{ key: "", label: "nothing" }, { key: ".", label: ". dot" }, { key: "_", label: "_ underscore" }, { key: "-", label: "- dash" }];
const newRow = (kind: Kind, sep = ""): Row => ({ kind, how: "all", a: 2, b: 3, text: "", sep });
const START: Row[] = [newRow("f"), newRow("l", ".")];
const isName = (k: Kind): k is NameKey => k === "f" || k === "m" || k === "l";
const clamp = (v: number) => Math.max(1, Math.min(20, Math.round(v) || 1));

/** one row -> its part of the pattern ('' = not finished: a fixed text part with no letters or digits) */
function rowKey(r: Row): string {
  if (r.kind === "text") {
    const t = r.text.toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 10);
    return t ? `{${t}}` : "";
  }
  if (!isName(r.kind)) return `{${r.kind}}`;
  const p: Part = r.how === "all" ? { name: r.kind, end: false, n: 0 }
    : r.how === "range" ? { name: r.kind, end: false, n: Math.max(1, r.b - r.a + 1), from: r.a }
    : { name: r.kind, end: r.how === "end", n: r.a };
  return partKey(p);
}

export default function PatternBuilder({ first = "jane", last = "smith", action = "Add", saved = [], exclude = [], onPick }: {
  first?: string; last?: string; action?: string; saved?: SavedFormat[]; exclude?: string[];
  onPick: (key: string) => void;
}) {
  const [mode, setMode] = useState<Mode>("parts");
  const [rows, setRows] = useState<Row[]>(START);
  const [ex, setEx] = useState({ f: first, m: EXAMPLE_EXTRA.m ?? "", l: last, birth: EXAMPLE_EXTRA.birth ?? "" });
  const [known, setKnown] = useState("");

  const f = nameParts(ex.f).join("") || "jane", l = nameParts(ex.l).join("") || "smith";
  const extra = { m: nameParts(ex.m).join(""), birth: ex.birth };
  const parts = rows.map(rowKey);
  const fromRows = parts.every(Boolean) ? cleanPattern(rows.map((r, i) => (i ? r.sep : "") + parts[i]).join("")) : "";
  const key = mode === "parts" ? fromRows : known;
  const local = key ? makeLocal(key, f, l, extra) : "";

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

  const set = (i: number, change: Partial<Row>) => setRows(rows.map((r, k) => (k === i ? { ...r, ...change } : r)));
  const sel = "rounded-md border border-slate-200 bg-white px-1.5 py-1 text-xs text-slate-700";
  const box = "rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700 placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none";
  const num = (v: number, on: (n: number) => void, label: string) => (
    <input type="number" min={1} max={20} value={v} aria-label={label} className={`${box} w-14`} onChange={(e) => on(clamp(Number(e.target.value)))} />
  );
  const tab = (m: Mode, text: string) => (
    <button key={m} type="button" onClick={() => setMode(m)}
            className={`rounded-md px-2 py-1 text-xs font-medium ${mode === m ? "bg-white text-slate-900 shadow-sm" : "text-slate-500 hover:text-slate-800"}`}>
      {text}
    </button>
  );

  return (
    <div className="space-y-2 text-xs normal-case tracking-normal">
      <div className="flex gap-1 rounded-lg bg-slate-100 p-0.5">
        {tab("parts", "Choose parts")}{tab("known", "Known rules")}
      </div>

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
                <select value={r.kind} onChange={(e) => set(i, { kind: e.target.value as Kind })} className={sel} aria-label="part">
                  {KINDS.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                </select>
                {isName(r.kind) && (
                  <select value={r.how} className={sel} aria-label="which letters" onChange={(e) => set(i, { how: e.target.value as How })}>
                    <option value="all">all of it</option>
                    <option value="start">letters from the start</option>
                    <option value="end">letters from the end</option>
                    <option value="range">letters from … to …</option>
                  </select>
                )}
                {isName(r.kind) && (r.how === "start" || r.how === "end") && num(r.a, (a) => set(i, { a }), "how many letters")}
                {isName(r.kind) && r.how === "range" && (
                  <>
                    {num(r.a, (a) => set(i, { a, b: Math.max(a, r.b) }), "from letter")}
                    <span className="text-slate-500">to</span>
                    {num(r.b, (b) => set(i, { b: Math.max(b, r.a) }), "to letter")}
                  </>
                )}
                {r.kind === "text" && (
                  <input value={r.text} onChange={(e) => set(i, { text: e.target.value })} placeholder="au" maxLength={10}
                         aria-label="fixed text" className={`${box} w-20 font-mono`} />
                )}
                {rows.length > 1 && (
                  <button type="button" title="remove this part" onClick={() => setRows(rows.filter((_, k) => k !== i).map((x, k) => (k ? x : { ...x, sep: "" })))}
                          className="px-1 text-slate-400 hover:text-rose-600">×</button>
                )}
              </div>
            </div>
          ))}
          {rows.length < MAX_PARTS && (
            <button type="button" onClick={() => setRows([...rows, newRow("l")])} className="ml-6 text-indigo-700 hover:underline">+ add a part</button>
          )}
          <div className="flex flex-wrap items-center gap-1 pt-1 text-slate-500">
            <span>Example</span>
            <input value={ex.f} onChange={(e) => setEx({ ...ex, f: e.target.value })} className={`${box} w-20`} aria-label="example first name" />
            <input value={ex.m} onChange={(e) => setEx({ ...ex, m: e.target.value })} className={`${box} w-16`} placeholder="middle" aria-label="example middle name" />
            <input value={ex.l} onChange={(e) => setEx({ ...ex, l: e.target.value })} className={`${box} w-24`} aria-label="example last name" />
            <input type="date" value={ex.birth} onChange={(e) => setEx({ ...ex, birth: e.target.value })} className={box} aria-label="example birth date" />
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
                {makeLocal(o.pattern, f, l, extra)}@ · {o.domains.join(", ")}{o.verified ? " · verified" : ""}{exclude.includes(o.pattern) ? " · in the list" : ""}
              </option>
            ))}
          </optgroup>
          <optgroup label="Other rules">
            {others.map((k) => <option key={k} value={k}>{makeLocal(k, f, l, extra)}@ · {describePattern(k)}</option>)}
          </optgroup>
        </select>
      )}

      <div className="flex items-center justify-between gap-2 border-t border-slate-200 pt-2">
        <span className="min-w-0 truncate">
          {key ? <><span className="font-mono text-slate-800">{local ? `${local}@` : "the example needs a middle name / birth date for this"}</span> <span className="text-slate-500">{describePattern(key)}</span></>
               : <span className="text-slate-400">{mode === "known" ? "nothing chosen yet" : parts.every(Boolean) ? "add a first, middle or last name" : "type the fixed text"}</span>}
        </span>
        <button type="button" disabled={!key} onClick={() => key && onPick(key)}
                className="shrink-0 rounded-md bg-slate-800 px-2.5 py-1 font-semibold text-white hover:bg-slate-900 disabled:opacity-40">
          {action}
        </button>
      </div>
    </div>
  );
}
