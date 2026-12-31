"use client";

import SubmitButton from "@/components/admin/SubmitButton";
import type { SavedFormat } from "@/lib/emailFinder";
import { EMAIL_MAX_CHOICES } from "@/lib/peopleEmail";
import { EMAIL_TICK_MAX } from "@/lib/peopleEmailPick";
import FindCombos from "../../emails/_parts/FindCombos";
import { START_FORM, useTicked } from "./StartBar";

// Find email: start for the ticked people (or the people of the ticked companies), or for all that match the filters
// (at most N, the most senior first). The row tick boxes sit in the table (PickRow, form = START_FORM).

export default function EmailStartBar({ action, query, total, view, saved = [] }: {
  action: (fd: FormData) => Promise<void>; query: string; total: number; view: "people" | "companies"; saved?: SavedFormat[];
}) {
  const n = useTicked();
  const btn = "inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold shadow-sm disabled:cursor-not-allowed disabled:opacity-40";
  const what = view === "companies" ? (n === 1 ? "company" : "companies") : (n === 1 ? "person" : "people");
  return (
    <form id={START_FORM} action={action} className="space-y-3 rounded-xl border border-indigo-100 bg-indigo-50/60 p-4">
      <input type="hidden" name="query" value={query} />
      <div className="grid gap-3 md:grid-cols-2">
        <FindCombos saved={saved} />
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input type="checkbox" name="needed" value="1" defaultChecked className="mt-1" />
          <span>Ask the mail server only what is needed<span className="block text-[11px] text-slate-500">The 3 most likely when the domain&apos;s pattern is known, only the address with a public profile, none on an accept-all domain.</span></span>
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <SubmitButton name="mode" value="selected" disabled={n === 0} pendingText="Reading public profiles…" className={`${btn} bg-indigo-600 text-white hover:bg-indigo-700`}>
          Find emails for {n} ticked {what}
        </SubmitButton>
        <span className="text-slate-500">or</span>
        <SubmitButton name="mode" value="all" disabled={total === 0} pendingText="Reading public profiles…" className={`${btn} border border-indigo-200 bg-white text-indigo-700 hover:bg-indigo-50`}>
          Find emails for all matching
        </SubmitButton>
        <label className="flex items-center gap-1.5 text-slate-600">at most
          <select name="max" defaultValue="5" className="rounded-md border border-slate-200 bg-white px-2 py-1.5 text-sm text-slate-800 shadow-sm">
            {EMAIL_MAX_CHOICES.map((m) => <option key={m} value={m}>{m} {m === 1 ? "person" : "people"}</option>)}
          </select>
        </label>
      </div>
      {(view === "companies" ? n > 0 : n > EMAIL_TICK_MAX) && (
        <p className="text-xs text-slate-500">One click takes at most {EMAIL_TICK_MAX} people{view === "companies" ? " of the ticked companies, the most senior first" : ""}.</p>
      )}
    </form>
  );
}
