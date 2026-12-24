"use client";

import { useEffect, useState } from "react";
import { FORM_ID } from "@/components/lists/ListBar";
import SubmitButton from "@/components/admin/SubmitButton";

/**
 * Selection bar of Admin > Email check > Database emails. Row tick boxes (RowCheck / SelectAll from ListBar) belong to
 * this form through form={FORM_ID}. Buttons: validate the ticked companies, every company matching the filters, or
 * only those never checked.
 */
export default function ValidateBar({ action, total, unchecked, query, back, label }: {
  action: (fd: FormData) => Promise<void>;
  total: number; unchecked: number;
  query: string; back: string; label: string;
}) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    const sync = () => setCount(document.querySelectorAll(`input[type=checkbox][name=ids][form=${FORM_ID}]:checked`).length);
    document.addEventListener("change", sync);
    sync();
    return () => document.removeEventListener("change", sync);
  }, []);
  const b = "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold shadow-sm transition disabled:cursor-not-allowed disabled:opacity-40";
  return (
    <form id={FORM_ID} action={action}
          className="flex flex-wrap items-center gap-2 rounded-xl border border-indigo-100 bg-indigo-50/60 px-3 py-2 text-sm">
      <input type="hidden" name="query" value={query} />
      <input type="hidden" name="back" value={back} />
      <input type="hidden" name="label" value={label} />
      <span className="font-semibold text-slate-800">
        {count > 0 ? `${count} selected` : <span className="font-normal text-slate-500">Tick companies, or validate all of them</span>}
      </span>
      <span className="mx-1 h-5 w-px bg-indigo-200" />
      <SubmitButton name="mode" value="selected" disabled={count === 0} pendingText="Starting…" className={`${b} bg-indigo-600 text-white hover:bg-indigo-700`}>
        ✓ Validate selected
      </SubmitButton>
      <SubmitButton name="mode" value="unchecked" disabled={unchecked === 0} pendingText="Starting…"
                    title="only the companies whose email was never checked"
                    className={`${b} border border-indigo-200 bg-white text-indigo-700 hover:bg-indigo-50`}>
        Validate {unchecked.toLocaleString()} not checked
      </SubmitButton>
      <SubmitButton name="mode" value="all" disabled={total === 0} pendingText="Starting…"
                    title="every company matching these filters, checked again now (max 20,000)"
                    className={`${b} border border-slate-200 bg-white text-slate-700 hover:bg-slate-50`}>
        Re-validate all {Math.min(total, 20000).toLocaleString()}
      </SubmitButton>
    </form>
  );
}
