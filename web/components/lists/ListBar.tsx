"use client";

import { useEffect, useState } from "react";

/**
 * Selection bar above a table (Companies / People). Row checkboxes live in the table as
 *   <input type="checkbox" name="ids" value={id} form={FORM_ID} />
 * so they belong to this bar's form even though they sit inside the table.
 * "Add selected" adds the ticked rows; "Add all N" adds every row matching the current filters (max 5,000).
 */
export const FORM_ID = "list-form";

function boxes(): HTMLInputElement[] {
  return [...document.querySelectorAll<HTMLInputElement>(`input[type=checkbox][name=ids][form=${FORM_ID}]`)];
}

/** the tick box in the table header: ticks / unticks every row on this page */
export function SelectAll() {
  const [state, setState] = useState<"none" | "some" | "all">("none");
  useEffect(() => {
    const sync = () => {
      const b = boxes(); const n = b.filter((x) => x.checked).length;
      setState(n === 0 ? "none" : n === b.length ? "all" : "some");
    };
    document.addEventListener("change", sync);
    sync();
    return () => document.removeEventListener("change", sync);
  }, []);
  return (
    <input type="checkbox" aria-label="Select all rows on this page" checked={state === "all"}
           ref={(el) => { if (el) el.indeterminate = state === "some"; }}
           onChange={(e) => { for (const x of boxes()) x.checked = e.target.checked; document.dispatchEvent(new Event("change")); }}
           className="h-4 w-4 cursor-pointer rounded border-slate-300 accent-indigo-600" />
  );
}

/** one row's tick box */
export function RowCheck({ id, label }: { id: number; label: string }) {
  return (
    <input type="checkbox" name="ids" value={id} form={FORM_ID} aria-label={`Select ${label}`}
           className="relative z-10 h-4 w-4 shrink-0 cursor-pointer rounded border-slate-300 accent-indigo-600" />
  );
}

export default function ListBar({ kind, lists, total, query, back, current, addAction, removeAction, validateAction }: {
  kind: "companies" | "people";
  lists: { id: number; name: string; items: number }[];
  total: number;
  query: string;                                  // current filters (to add "all matching")
  back: string;                                   // where to come back to after saving
  current?: { id: number; name: string } | null;  // set when the table is showing one list
  addAction: (fd: FormData) => Promise<void>;
  removeAction: (fd: FormData) => Promise<void>;
  validateAction?: (fd: FormData) => Promise<void>;   // admins: check the emails of the ticked companies now
}) {
  const [count, setCount] = useState(0);
  const [listId, setListId] = useState<string>(lists[0] ? String(lists[0].id) : "new");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const sync = () => setCount(boxes().filter((x) => x.checked).length);
    document.addEventListener("change", sync);
    sync();
    return () => document.removeEventListener("change", sync);
  }, []);
  const noun = kind === "companies" ? "companies" : "people";
  const btn = "rounded-lg px-3 py-1.5 text-sm font-semibold shadow-sm transition disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <form id={FORM_ID} action={addAction} onSubmit={() => setBusy(true)}
          className="flex flex-wrap items-center gap-2 rounded-xl border border-indigo-100 bg-indigo-50/60 px-3 py-2 text-sm">
      <input type="hidden" name="kind" value={kind} />
      <input type="hidden" name="query" value={query} />
      <input type="hidden" name="back" value={back} />
      <span className="font-semibold text-slate-800">
        {count > 0 ? `${count} selected` : <span className="font-normal text-slate-500">Tick rows to save them to a list</span>}
      </span>
      <span className="mx-1 h-5 w-px bg-indigo-200" />
      <label className="flex items-center gap-1.5 text-slate-600">Save to
        <select name="list_id" value={listId} onChange={(e) => setListId(e.target.value)}
                className="rounded-md border border-slate-200 bg-white px-2 py-1 text-sm text-slate-800 shadow-sm">
          {lists.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.items.toLocaleString()})</option>)}
          <option value="new">+ New list…</option>
        </select>
      </label>
      {listId === "new" && (
        <input name="new_name" required maxLength={80} placeholder={`New ${noun} list name`}
               className="w-48 rounded-md border border-slate-200 bg-white px-2 py-1 text-sm shadow-sm focus:border-indigo-400 focus:outline-none" />
      )}
      <button type="submit" name="mode" value="selected" disabled={busy || count === 0}
              className={`${btn} bg-indigo-600 text-white hover:bg-indigo-700`}>Add selected</button>
      <button type="submit" name="mode" value="all" disabled={busy || total === 0}
              title="adds every row that matches the current filters (up to 5,000)"
              className={`${btn} border border-indigo-200 bg-white text-indigo-700 hover:bg-indigo-50`}>
        Add all {Math.min(total, 5000).toLocaleString()} results
      </button>
      {validateAction && (
        <button type="submit" formAction={validateAction} formNoValidate name="mode" value="selected" disabled={busy || count === 0}
                title="check the emails of the ticked companies now (shows on Admin > Email check)"
                className={`${btn} border border-emerald-200 bg-white text-emerald-700 hover:bg-emerald-50`}>
          ✓ Validate emails
        </button>
      )}
      {current && (
        <>
          <input type="hidden" name="list_id_current" value={current.id} />
          <button type="submit" formAction={removeAction} formNoValidate disabled={busy || count === 0}
                  className={`${btn} ml-auto border border-rose-200 bg-white text-rose-700 hover:bg-rose-50`}>
            Remove selected from “{current.name}”
          </button>
        </>
      )}
      {busy && <span className="text-xs text-slate-500">saving…</span>}
    </form>
  );
}
