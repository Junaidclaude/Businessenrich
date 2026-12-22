"use client";

import { useEffect, useState } from "react";

/**
 * The table always uses the full width. The "Filters" button opens the filter panel as a slide-over
 * on top of the page (dark backdrop behind it). Close it with ✕, the backdrop, or the Escape key.
 * Applying filters reloads the page, so the panel closes and the results show straight away.
 */
export default function FilterShell({ panel, header, children, active }: {
  panel: React.ReactNode; header: React.ReactNode; children: React.ReactNode; active: number; storageKey?: string;
}) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("keydown", onKey);
    const old = document.body.style.overflow;
    document.body.style.overflow = "hidden";           // the page behind does not scroll while the panel is open
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = old; };
  }, [open]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => setOpen(true)} aria-expanded={open}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-indigo-200 hover:bg-indigo-50 hover:text-indigo-700">
          <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2} aria-hidden="true">
            <path d="M3 5h18M6 12h12M10 19h4" strokeLinecap="round" />
          </svg>
          Filters
          {active > 0 && <span className="rounded-full bg-indigo-600 px-1.5 text-[11px] text-white">{active}</span>}
        </button>
        <div className="min-w-0 flex-1">{header}</div>
      </div>

      {children}

      {/* backdrop + slide-over panel (kept in the page so the form keeps its values; hidden when closed) */}
      <div onClick={() => setOpen(false)} aria-hidden="true"
           className={`fixed inset-0 z-40 bg-slate-900/40 backdrop-blur-[1px] transition-opacity duration-300 ${open ? "opacity-100" : "pointer-events-none opacity-0"}`} />
      <aside role="dialog" aria-modal="true" aria-label="Filters" aria-hidden={!open}
             className={`fixed inset-y-0 left-0 z-50 flex w-[22rem] max-w-[90vw] flex-col bg-white shadow-2xl transition-transform duration-300 ease-out ${open ? "translate-x-0" : "pointer-events-none -translate-x-full"}`}>
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <span className="text-base font-bold text-slate-900">Filters{active > 0 ? ` (${active})` : ""}</span>
          <button type="button" onClick={() => setOpen(false)} aria-label="Close filters"
                  className="rounded-md px-2 py-1 text-lg leading-none text-slate-500 hover:bg-slate-100 hover:text-slate-800">✕</button>
        </div>
        <div className={`${open ? "" : "invisible"} min-h-0 flex-1 overflow-y-auto [scrollbar-width:thin]`}>{panel}</div>
      </aside>
    </div>
  );
}
