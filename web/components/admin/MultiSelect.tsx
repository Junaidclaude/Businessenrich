"use client";

import { useEffect, useRef, useState } from "react";

// A drop-down with several choices: a search box and a tick list. Sends one hidden field per chosen value (same
// name), so a GET form gives ?name=a&name=b.

export default function MultiSelect({ name, options, initial = [], placeholder = "Any", searchable = false }: {
  name: string;
  options: { value: string; label: string; note?: string }[];
  initial?: string[];
  placeholder?: string;
  searchable?: boolean;
}) {
  const [chosen, setChosen] = useState<string[]>(initial.filter((v) => options.some((o) => o.value === v)));
  const [open, setOpen] = useState(false);
  const [find, setFind] = useState("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const toggle = (v: string) => setChosen(chosen.includes(v) ? chosen.filter((x) => x !== v) : [...chosen, v]);
  const shown = options.filter((o) => !find || o.label.toLowerCase().includes(find.toLowerCase()));
  const names = options.filter((o) => chosen.includes(o.value)).map((o) => o.label);
  const text = !names.length ? placeholder : names.length <= 2 ? names.join(", ") : `${names.length} chosen`;

  return (
    <div ref={box} className="relative">
      {chosen.map((v) => <input key={v} type="hidden" name={name} value={v} />)}
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
              className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-sm normal-case tracking-normal text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100">
        <span className={`truncate ${names.length ? "" : "text-slate-500"}`}>{text}</span>
        <span className="text-xs text-slate-400">▾</span>
      </button>
      {open && (
        <div className="absolute left-0 right-0 z-50 mt-1 rounded-lg border border-slate-200 bg-white p-2 normal-case tracking-normal shadow-lg">
          {searchable && (
            <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Search…" autoFocus
                   className="mb-1.5 w-full rounded-md border border-slate-200 px-2 py-1 text-sm font-normal focus:border-indigo-400 focus:outline-none" />
          )}
          <div className="max-h-60 space-y-0.5 overflow-y-auto">
            {shown.map((o) => (
              <label key={o.value} className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-sm font-normal text-slate-700 hover:bg-slate-50">
                <input type="checkbox" checked={chosen.includes(o.value)} onChange={() => toggle(o.value)} />
                <span className="flex-1 truncate">{o.label}</span>
                {o.note && <span className="text-[11px] text-slate-400">{o.note}</span>}
              </label>
            ))}
            {!shown.length && <p className="px-1 py-1 text-xs font-normal text-slate-400">Nothing matches.</p>}
          </div>
          {chosen.length > 0 && (
            <button type="button" onClick={() => setChosen([])} className="mt-1.5 text-xs font-normal text-slate-500 underline hover:text-slate-800">Clear</button>
          )}
        </div>
      )}
    </div>
  );
}
