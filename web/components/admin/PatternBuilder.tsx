"use client";

import { useState } from "react";
import { cleanPattern, makeLocal } from "@/lib/emailFinder";

// An address format made by choosing its parts (no syntax to learn): up to 3 parts of the name, with a separator
// between them, and the address it makes for the example name shown as you choose. Used by the Find email
// combinations (FindCombos) and Company email formats (FormatField).

const PARTS: { key: string; label: (f: string, l: string) => string }[] = [
  { key: "first", label: (f) => `first name (${f})` },
  { key: "f", label: (f) => `first name, 1 letter (${f.slice(0, 1)})` },
  { key: "f2", label: (f) => `first name, 2 letters (${f.slice(0, 2)})` },
  { key: "f3", label: (f) => `first name, 3 letters (${f.slice(0, 3)})` },
  { key: "last", label: (_, l) => `last name (${l})` },
  { key: "l", label: (_, l) => `last name, 1 letter (${l.slice(0, 1)})` },
  { key: "l2", label: (_, l) => `last name, 2 letters (${l.slice(0, 2)})` },
  { key: "l3", label: (_, l) => `last name, 3 letters (${l.slice(0, 3)})` },
];
const SEPS = [{ key: "", label: "nothing" }, { key: ".", label: "." }, { key: "_", label: "_" }, { key: "-", label: "-" }];

export default function PatternBuilder({ first = "jane", last = "smith", domain = "", action = "Add", onPick }: {
  first?: string; last?: string; domain?: string; action?: string; onPick: (key: string) => void;
}) {
  const [parts, setParts] = useState<string[]>(["first", "last", ""]);
  const [seps, setSeps] = useState<string[]>([".", ""]);
  const used = parts.filter(Boolean);
  const key = cleanPattern(used.map((p, i) => (i ? (seps[i - 1] ?? "") : "") + p).join(""));
  const local = key ? makeLocal(key, first, last || "smith") : "";
  const sel = "rounded-md border border-slate-200 bg-white px-1.5 py-1 text-xs text-slate-700";
  const label = (k: string) => PARTS.find((p) => p.key === k)?.label(first, last || "smith") ?? k;
  const part = (i: number) => (
    <select value={parts[i]} className={sel} aria-label={`part ${i + 1}`}
            onChange={(e) => setParts(parts.map((p, k) => (k === i ? e.target.value : i === 1 && k === 2 && !e.target.value ? "" : p)))}>
      {i > 0 && <option value="">(none)</option>}
      {PARTS.map((p) => <option key={p.key} value={p.key}>{label(p.key)}</option>)}
    </select>
  );
  const sep = (i: number) => (
    <select value={seps[i]} className={sel} aria-label={`separator ${i + 1}`}
            onChange={(e) => setSeps(seps.map((s, k) => (k === i ? e.target.value : s)))}>
      {SEPS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
    </select>
  );
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-1">
        {part(0)}
        {sep(0)}
        {part(1)}
        {parts[1] && <>{sep(1)}{part(2)}</>}
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-xs text-slate-600">{local ? `${local}@${domain || "…"}` : "choose the parts"}</span>
        <button type="button" disabled={!key} onClick={() => key && onPick(key)}
                className="shrink-0 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          {action}{key ? ` ${key}` : ""}
        </button>
      </div>
    </div>
  );
}
