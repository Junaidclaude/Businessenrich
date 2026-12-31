"use client";

import { useEffect, useState } from "react";
import SubmitButton from "@/components/admin/SubmitButton";
import { LINKEDIN_CHOICES, LINKEDIN_DAY_MAX, MAX_CHOICES } from "@/lib/peopleSources";
import SourcePicker from "./SourcePicker";

// Find people: how (SourcePicker) + start for the ticked companies or for all that match the filters. The row tick
// boxes sit in the table: <input name="ids" form={START_FORM}>, so they belong to this form.

export const START_FORM = "pf-start";

function boxes(): HTMLInputElement[] {
  return [...document.querySelectorAll<HTMLInputElement>(`input[type=checkbox][name=ids][form=${START_FORM}]`)];
}

export function useTicked() {
  const [n, setN] = useState(0);
  useEffect(() => {
    const sync = () => setN(boxes().filter((x) => x.checked).length);
    document.addEventListener("change", sync);
    sync();
    return () => document.removeEventListener("change", sync);
  }, []);
  return n;
}

/** the header tick box: every row on this page */
export function PickAll({ what = "company" }: { what?: string }) {
  const n = useTicked();
  const [all, setAll] = useState(0);
  useEffect(() => setAll(boxes().length), []);
  return (
    <input type="checkbox" aria-label={`Tick every ${what} on this page`} checked={all > 0 && n === all}
           ref={(el) => { if (el) el.indeterminate = n > 0 && n < all; }}
           onChange={(e) => { for (const x of boxes()) x.checked = e.target.checked; document.dispatchEvent(new Event("change")); }}
           className="h-4 w-4 cursor-pointer rounded border-slate-300 accent-indigo-600" />
  );
}

export function PickRow({ id, label }: { id: number; label: string }) {
  return <input type="checkbox" name="ids" value={id} form={START_FORM} aria-label={`Tick ${label}`}
                className="h-4 w-4 cursor-pointer rounded border-slate-300 accent-indigo-600" />;
}

export default function StartBar({ action, query, total, initialSource }: {
  action: (fd: FormData) => Promise<void>; query: string; total: number; initialSource?: string;
}) {
  const n = useTicked();
  const [source, setSource] = useState(initialSource ?? "website");
  const li = source === "linkedin";
  const choices = li ? LINKEDIN_CHOICES : MAX_CHOICES;
  const btn = "inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold shadow-sm disabled:cursor-not-allowed disabled:opacity-40";
  return (
    <form id={START_FORM} action={action} className="space-y-3 rounded-xl border border-indigo-100 bg-indigo-50/60 p-4">
      <input type="hidden" name="query" value={query} />
      <div className="max-w-md"><SourcePicker initial={initialSource} onSource={setSource} /></div>
      {li && (
        <p className="text-xs text-slate-600">
          Your PC opens one company at a time, 1–2 minutes apart, with a break after every 5, and stops at {LINKEDIN_DAY_MAX} companies in 24 hours. A bigger search goes on the next day.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <SubmitButton name="mode" value="selected" disabled={n === 0} pendingText="Starting…" className={`${btn} bg-indigo-600 text-white hover:bg-indigo-700`}>
          Start for {n} ticked
        </SubmitButton>
        <span className="text-slate-500">or</span>
        <SubmitButton name="mode" value="all" disabled={total === 0} pendingText="Starting…" className={`${btn} border border-indigo-200 bg-white text-indigo-700 hover:bg-indigo-50`}>
          Start for all matching
        </SubmitButton>
        <label className="flex items-center gap-1.5 text-slate-600">at most
          <select key={li ? "li" : "all"} name="max" defaultValue={li ? "5" : "25"} className="rounded-md border border-slate-200 bg-white px-2 py-1.5 text-sm text-slate-800 shadow-sm">
            {choices.map((m) => <option key={m} value={m}>{m.toLocaleString()}</option>)}
          </select>
        </label>
      </div>
    </form>
  );
}
