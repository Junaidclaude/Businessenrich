"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

// "Columns" button: tick which columns the table shows. The choice goes into the URL (?cols=...) and is
// remembered in this browser, so the next visit opens with the same columns.
export default function ColumnPicker({ all, chosen, defaults, storageKey = "companies.cols" }: {
  all: { key: string; label: string; group: string }[]; chosen: string[]; defaults: string[]; storageKey?: string;
}) {
  const router = useRouter();
  const sp = useSearchParams();
  const [open, setOpen] = useState(false);
  const [sel, setSel] = useState<string[]>(chosen);
  const box = useRef<HTMLDivElement>(null);

  // first visit without ?cols: use the columns saved in this browser
  useEffect(() => {
    if (sp.get("cols")) return;
    const saved = window.localStorage.getItem(storageKey);
    if (saved && saved !== chosen.join(",")) {
      const p = new URLSearchParams(sp.toString());
      p.set("cols", saved);
      router.replace(`?${p.toString()}`);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const apply = (keys: string[]) => {
    const ordered = all.map((c) => c.key).filter((k) => keys.includes(k));
    window.localStorage.setItem(storageKey, ordered.join(","));
    const p = new URLSearchParams(sp.toString());
    p.set("cols", ordered.join(","));
    router.push(`?${p.toString()}`, { scroll: false });
    setOpen(false);
  };
  const groups = [...new Set(all.map((c) => c.group))];

  return (
    <div className="relative" ref={box}>
      <button type="button" onClick={() => { setSel(chosen); setOpen(!open); }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 shadow-sm hover:bg-slate-50">
        <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2} aria-hidden="true"><path d="M4 4h4v16H4zM10 4h4v16h-4zM16 4h4v16h-4z" /></svg>
        Columns <span className="rounded bg-slate-100 px-1.5 text-xs">{chosen.length + 1}</span>
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-2 w-[34rem] rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
          <div className="grid grid-cols-3 gap-4">
            {groups.map((g) => (
              <div key={g}>
                <div className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-400">{g}</div>
                {all.filter((c) => c.group === g).map((c) => (
                  <label key={c.key} className="flex cursor-pointer items-center gap-2 py-0.5 text-sm text-slate-700">
                    <input type="checkbox" checked={sel.includes(c.key)} className="h-4 w-4 accent-indigo-600"
                           onChange={(e) => setSel(e.target.checked ? [...sel, c.key] : sel.filter((k) => k !== c.key))} />
                    {c.label}
                  </label>
                ))}
              </div>
            ))}
          </div>
          <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3">
            <span className="flex gap-3 text-xs">
              <button type="button" onClick={() => setSel(all.map((c) => c.key))} className="font-medium text-indigo-600 hover:underline">All</button>
              <button type="button" onClick={() => setSel(defaults)} className="font-medium text-indigo-600 hover:underline">Default</button>
            </span>
            <button type="button" onClick={() => apply(sel)} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700">Show columns</button>
          </div>
          <p className="mt-2 text-[11px] text-slate-400">“Company” is always shown. Many columns? Scroll the table left / right with the bar under it (or Shift + mouse wheel).</p>
        </div>
      )}
    </div>
  );
}
