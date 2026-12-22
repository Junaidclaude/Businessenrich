"use client";

import { useId, useMemo, useState } from "react";

import { OWN, type KwItem } from "@/lib/keywords";

/**
 * Keyword picker, level-wise: Group -> Sub-group -> Category, plus a search box over all keywords.
 * Uncontrolled (in a GET form): pass `name`, the chosen text is sent in a hidden input.
 * Controlled (Run panel): pass `value` + `onChange`.
 */
export default function KeywordPicker({ items, name, value, onChange, disabled, box }: {
  items: KwItem[]; name?: string; value?: string; onChange?: (text: string) => void; disabled?: boolean; box: string;
}) {
  const listId = useId();
  const [own, setOwn] = useState(value ?? "");
  const text = onChange ? (value ?? "") : own;
  const set = (t: string) => (onChange ? onChange(t) : setOwn(t));

  const byText = useMemo(() => new Map(items.map((i) => [i.t, i])), [items]);
  const current = byText.get(text.trim().toLowerCase());
  const [g, setG] = useState(current?.g ?? "");
  const [s, setS] = useState(current?.s ?? "");

  // groups: Google ones first (3), then the Overture paths, then own keywords
  const groups = useMemo(() => {
    const seen = [...new Set(items.map((i) => i.g))];
    const rank = (x: string) => (x === OWN ? 2 : x.startsWith("Overture") ? 1 : 0);
    return seen.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  }, [items]);
  const subs = useMemo(() => [...new Set(items.filter((i) => i.g === g && i.s).map((i) => i.s))].sort(), [items, g]);
  const leaves = useMemo(() => items.filter((i) => i.g === g && i.s === s).map((i) => i.t), [items, g, s]);
  const count = (gg: string) => items.filter((i) => i.g === gg).length;

  const pickSearch = (t: string) => {
    set(t);
    const hit = byText.get(t.trim().toLowerCase());
    if (hit) { setG(hit.g); setS(hit.s); }
  };
  const sel = `${box} mt-1 block disabled:opacity-50`;

  return (
    <span className="flex flex-wrap items-end gap-2">
      {name && <input type="hidden" name={name} value={text} />}
      <label className="text-xs text-slate-500">1. Group
        <select value={g} disabled={disabled} onChange={(e) => { setG(e.target.value); setS(""); }} className={`${sel} w-52`}>
          <option value="">choose…</option>
          {groups.map((x) => <option key={x} value={x}>{x} ({count(x)})</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-500">2. Sub-group
        <select value={s} disabled={disabled || !g || subs.length === 0} onChange={(e) => setS(e.target.value)} className={`${sel} w-52`}>
          <option value="">{subs.length ? "(directly in the group)" : "—"}</option>
          {subs.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-500">3. Category ({leaves.length})
        <select value={leaves.includes(text) ? text : ""} disabled={disabled || !g || leaves.length === 0}
                onChange={(e) => e.target.value && set(e.target.value)} className={`${sel} w-56`}>
          <option value="">choose…</option>
          {leaves.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
      </label>
      <label className="text-xs text-slate-500">or search all
        <input value={text} list={listId} autoComplete="off" disabled={disabled} placeholder="e.g. dentist"
               onChange={(e) => pickSearch(e.target.value)} className={`${sel} w-56`} />
        <datalist id={listId}>{items.map((i) => <option key={i.t} value={i.t} />)}</datalist>
      </label>
    </span>
  );
}
