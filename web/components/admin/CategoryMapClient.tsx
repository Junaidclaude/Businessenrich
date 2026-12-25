"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  addItem, loadCategoryMap, setGoogleItem, setKeywordItem, type NData, type NItem,
} from "@/app/admin/categories/actions";

// Categories page (YOUR category list): what Google calls a business -> one of your subcategories.
const fmt = (n: number) => n.toLocaleString("en-US");
const th = "sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-600";
const td = "border-b border-slate-100 px-3 py-1.5 align-middle";

type Target = { kind: "google"; text: string; count: number; current: string | null }
            | { kind: "keyword"; id: number; text: string; count: number; current: string | null };

/** words for matching: lower case, plural "s" off, short words skipped */
const words = (s: string) => s.toLowerCase().replace(/&/g, " and ").split(/[^a-z0-9]+/)
  .filter((w) => w.length >= 3 && w !== "and" && w !== "the" && w !== "for").map((w) => w.replace(/(ies)$/, "y").replace(/s$/, ""));

export default function CategoryMapClient({ initial }: { initial: NData }) {
  const [d, setD] = useState(initial);
  const [pick, setPick] = useState<Target | null>(null);
  const [show, setShow] = useState<"all" | "todo">("all");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const groupName = useMemo(() => new Map(d.groups.map((g) => [g.id, g.name])), [d.groups]);
  const itemOf = useMemo(() => new Map(d.items.map((i) => [i.id, i])), [d.items]);
  const label = (id: string | null) => {
    const i = id ? itemOf.get(id) : undefined;
    return i ? { group: groupName.get(i.group_id) ?? i.group_id, name: i.name, id: i.id } : null;
  };

  async function act(work: () => Promise<{ data?: { changed: number }; error?: string }>, what: string) {
    setBusy(true); setError(null); setMsg(null);
    try {
      const r = await work();
      if (r.error) { setError(r.error); return; }
      setPick(null);
      const fresh = await loadCategoryMap();
      if (fresh.error) setError(fresh.error); else if (fresh.data) setD(fresh.data);
      setMsg(`${what}: ${fmt(r.data?.changed ?? 0)} business(es) changed.`);
    } finally {
      setBusy(false);
    }
  }

  const google = show === "todo" ? d.google.filter((g) => g.no_category > 0) : d.google;
  const tile = (t: string, v: number, cls = "text-slate-900") => (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div className="text-xs text-slate-500">{t}</div>
      <div className={`text-2xl font-semibold tabular-nums ${cls}`}>{fmt(v)}</div>
    </div>
  );

  return (
    <div className="space-y-4">
      {error && <div className="rounded bg-red-50 p-3 text-sm text-red-700" role="alert">{error} <button className="ml-2 underline" onClick={() => setError(null)}>close</button></div>}
      {msg && <div className="rounded bg-emerald-50 p-3 text-sm text-emerald-800" aria-live="polite">{msg}</div>}

      <section className="grid gap-3 sm:grid-cols-3">
        {tile("Businesses", d.totals.all)}
        {tile("With a subcategory", d.totals.with_item, "text-emerald-700")}
        {tile("Without a subcategory", d.totals.without, d.totals.without ? "text-orange-700" : "text-slate-900")}
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 text-[13px] text-slate-700 shadow-sm">
        <div className="text-sm font-semibold text-slate-900">Automatic: nobody has to choose</div>
        <p className="mt-1">
          Each business gets one subcategory of <Link href="/admin/category-list" className="text-indigo-700 hover:underline">your category list</Link>.
          The first rule that works: <b>your choice</b> on this page → the subcategory of the <b>keyword you searched</b> on
          the Collect page (the first keyword that found the business) → the Overture category id → the old category →
          Google&apos;s category name (only if nothing else works).
        </p>
        <p className="mt-1">
          The category Google Maps shows is kept as the <b>Google business tag</b>. A business that is already in the
          database keeps its subcategory when another keyword finds it again.
        </p>
        <p className="mt-1 text-xs text-slate-500">
          The worker runs this after every Google / Overture job (only new or changed rows). A choice made here is used at
          once and every change is logged (value before + after).
        </p>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">What Google calls it → your subcategory</h2>
            <p className="text-xs text-slate-600">Change a row only if you want something else (your choice always wins).</p>
          </div>
          <div className="inline-flex overflow-hidden rounded-md border border-slate-300 text-sm" role="group" aria-label="Show">
            {([["todo", `Some without (${d.google.filter((g) => g.no_category > 0).length})`], ["all", `All (${d.google.length})`]] as const).map(([v, l]) => (
              <button key={v} onClick={() => setShow(v)} aria-pressed={show === v}
                className={`min-h-8 px-3 ${show === v ? "bg-slate-800 text-white" : "bg-white text-slate-700 hover:bg-slate-50"}`}>{l}</button>
            ))}
          </div>
        </div>
        <div className="max-h-[520px] overflow-auto rounded-lg border border-slate-200">
          <table className="w-full min-w-[860px] border-separate border-spacing-0 text-[13px]">
            <thead><tr>
              <th scope="col" className={th}>Google says</th>
              <th scope="col" className={`${th} w-24 text-right`}>Businesses</th>
              <th scope="col" className={`${th} w-28 text-right`}>Without</th>
              <th scope="col" className={th}>Your subcategory</th>
              <th scope="col" className={`${th} w-20`}><span className="sr-only">Action</span></th>
            </tr></thead>
            <tbody>
              {google.length === 0 && <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">Nothing here.</td></tr>}
              {google.map((g) => {
                const cur = g.chosen_item_id ?? g.item_id;
                const l = label(cur);
                return (
                  <tr key={g.text_key}>
                    <td className={`${td} font-medium`}>{g.google_category}</td>
                    <td className={`${td} text-right tabular-nums`}>{fmt(g.businesses)}</td>
                    <td className={`${td} text-right tabular-nums ${g.no_category ? "text-orange-700" : "text-slate-400"}`}>{fmt(g.no_category)}</td>
                    <td className={td}>
                      {l ? (
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="text-slate-500">{l.group} ›</span>
                          <span className="text-slate-900">{l.name}</span>
                          <span className="text-[11px] text-slate-400">{l.id}</span>
                          {g.chosen_item_id
                            ? <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] text-indigo-700" title="chosen on this page">your choice</span>
                            : <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-700" title="set by the automatic rules">auto</span>}
                          {g.items > 1 && <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-800"
                            title="businesses with this Google name have different subcategories (e.g. an Overture category came first)">{g.items} different</span>}
                        </span>
                      ) : <span className="text-orange-700">no subcategory yet</span>}
                    </td>
                    <td className={td}>
                      <button className="text-sm text-blue-700 hover:underline"
                        onClick={() => setPick({ kind: "google", text: g.google_category, count: g.businesses, current: cur })}>
                        {cur ? "Change" : "Choose"}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <h2 className="text-base font-semibold">Search words → default subcategory</h2>
        <p className="mb-2 text-xs text-slate-600">
          Used for businesses a search word found on Google that get no subcategory from the rules above. Saving one gives
          it only to those businesses; a business that already has a subcategory is never changed here.
        </p>
        <div className="max-h-[360px] overflow-auto rounded-lg border border-slate-200">
          <table className="w-full min-w-[760px] border-separate border-spacing-0 text-[13px]">
            <thead><tr>
              <th scope="col" className={th}>Search word</th>
              <th scope="col" className={`${th} w-24 text-right`}>Businesses</th>
              <th scope="col" className={`${th} w-28 text-right`}>Without</th>
              <th scope="col" className={th}>Default subcategory</th>
              <th scope="col" className={`${th} w-20`}><span className="sr-only">Action</span></th>
            </tr></thead>
            <tbody>
              {d.keywords.length === 0 && <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">No search word has found Google businesses yet.</td></tr>}
              {d.keywords.map((k) => {
                const l = label(k.category_item_id);
                return (
                  <tr key={k.keyword_id}>
                    <td className={`${td} font-medium`}>
                      <Link href={`/admin/keywords/${k.keyword_id}`} className="hover:text-indigo-700 hover:underline">{k.keyword}</Link>
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{fmt(k.businesses)}</td>
                    <td className={`${td} text-right tabular-nums ${k.no_category ? "text-orange-700" : "text-slate-400"}`}>{fmt(k.no_category)}</td>
                    <td className={td}>
                      {l ? <span><span className="text-slate-500">{l.group} › </span>{l.name} <span className="text-[11px] text-slate-400">{l.id}</span></span>
                         : <span className="text-slate-400">none (own keyword)</span>}
                    </td>
                    <td className={td}>
                      <button className="text-sm text-blue-700 hover:underline"
                        onClick={() => setPick({ kind: "keyword", id: k.keyword_id, text: k.keyword, count: k.businesses, current: k.category_item_id })}>
                        {l ? "Change" : "Choose"}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {pick && (
        <Picker d={d} target={pick} busy={busy} onClose={() => setPick(null)} groupName={groupName}
          onUse={(item) => act(() => pick.kind === "google" ? setGoogleItem(pick.text, item) : setKeywordItem(pick.id, item),
                               `“${pick.text}” → ${itemOf.get(item)?.name ?? item}`)}
          onCreate={async (group, name) => {
            setBusy(true); setError(null);
            const r = await addItem(group, name);
            setBusy(false);
            if (r.error || !r.data) { setError(r.error ?? "could not add"); return; }
            const id = r.data.id;
            await act(() => pick.kind === "google" ? setGoogleItem(pick.text, id) : setKeywordItem(pick.id, id),
                      `${r.data.existed ? "Existing" : "New"} subcategory ${name} (${id})`);
          }} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ picker (dialog)
function Picker({ d, target, busy, groupName, onClose, onUse, onCreate }: {
  d: NData; target: Target; busy: boolean; groupName: Map<string, string>; onClose: () => void;
  onUse: (item: string) => void; onCreate: (group: string, name: string) => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Set<string>>(() => {
    const cur = d.items.find((i) => i.id === target.current);
    return new Set(cur ? [cur.group_id] : []);
  });
  const [chosen, setChosen] = useState<NItem | null>(null);
  const [newIn, setNewIn] = useState<string | null>(null);
  const [newName, setNewName] = useState(target.text.replace(/^\w/, (c) => c.toUpperCase()));
  const inputRef = useRef<HTMLInputElement>(null);
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; }, [onClose]);
  useEffect(() => {
    inputRef.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") closeRef.current(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, []);

  const byGroup = useMemo(() => {
    const m = new Map<string, NItem[]>();
    for (const i of d.items) (m.get(i.group_id) ?? m.set(i.group_id, []).get(i.group_id)!).push(i);
    return m;
  }, [d.items]);

  // suggestions: subcategories sharing the most words with the Google text (name + keywords)
  const suggestions = useMemo(() => {
    const t = new Set(words(target.text));
    const exact = target.text.trim().toLowerCase();
    return d.items.map((i) => {
      const names = [i.name, ...i.kw];
      if (names.some((n) => n.toLowerCase() === exact)) return { i, score: 100 };
      const w = new Set(names.flatMap(words));
      let score = 0;
      for (const x of t) if (w.has(x)) score++;
      return { i, score: score / Math.max(1, t.size) };
    }).filter((x) => x.score >= 0.5).sort((a, b) => b.score - a.score || a.i.name.length - b.i.name.length).slice(0, 8).map((x) => x.i);
  }, [d.items, target.text]);

  const needle = q.trim().toLowerCase();
  const found = needle.length >= 2
    ? d.items.filter((i) => i.name.toLowerCase().includes(needle) || i.kw.some((k) => k.toLowerCase().includes(needle)))
    : [];
  const foundGroups = needle.length >= 2 ? d.groups.filter((g) => g.name.toLowerCase().includes(needle)) : [];
  const what = target.kind === "google" ? `Google category “${target.text}”` : `search word “${target.text}”`;
  const choose = (i: NItem) => { setChosen(i); setNewIn(null); };

  const itemRow = (i: NItem, showGroup: boolean, indent = false) => {
    const isNow = i.id === target.current;
    const kwHit = needle.length >= 2 && !i.name.toLowerCase().includes(needle) ? i.kw.find((k) => k.toLowerCase().includes(needle)) : undefined;
    return (
      <div key={i.id} className={`flex items-center gap-2 border-b border-slate-100 px-2 py-1 text-[13px] ${chosen?.id === i.id ? "bg-blue-50" : ""}`}>
        <div className={`flex min-w-0 flex-1 flex-wrap items-center gap-1.5 ${indent ? "pl-8" : ""}`}>
          <span className="truncate">{i.name}</span>
          <span className="text-[11px] text-slate-400">{i.id}</span>
          {i.source === "overture" && <span className="rounded bg-sky-50 px-1 text-[10px] text-sky-700">from Overture</span>}
          {kwHit && <span className="text-[11px] text-amber-700">keyword: {kwHit}</span>}
          {showGroup && <span className="truncate text-[11px] text-slate-400">in {groupName.get(i.group_id)}</span>}
          {isNow && <span className="rounded bg-slate-100 px-1.5 text-[11px] text-slate-600">now</span>}
        </div>
        <button onClick={() => choose(i)} disabled={isNow}
          className="flex-none rounded border border-slate-300 px-2 py-0.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40">Use</button>
      </div>
    );
  };
  const groupRow = (g: { id: string; name: string }) => {
    const isOpen = open.has(g.id) || needle.length >= 2;
    return (
      <div key={g.id}>
        <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50/60 px-2 py-1 text-[13px]">
          <button onClick={() => setOpen((s) => { const n = new Set(s); if (n.has(g.id)) n.delete(g.id); else n.add(g.id); return n; })}
            aria-expanded={isOpen} className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
            <svg viewBox="0 0 20 20" className={`h-3.5 w-3.5 flex-none text-slate-500 transition-transform ${isOpen ? "rotate-90" : ""}`} aria-hidden="true">
              <path d="M7 5l6 5-6 5" fill="none" stroke="currentColor" strokeWidth="2" /></svg>
            <span className="truncate font-semibold">{g.name}</span>
            <span className="text-[11px] text-slate-400">{g.id} · {byGroup.get(g.id)?.length ?? 0}</span>
          </button>
          <button onClick={() => { setNewIn(g.id); setChosen(null); }} title={`add a new subcategory in ${g.name}`}
            className="flex-none rounded px-1.5 py-0.5 text-xs text-slate-600 hover:bg-slate-100">+ New here</button>
        </div>
        {isOpen && (byGroup.get(g.id) ?? []).map((i) => itemRow(i, false, true))}
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/40 p-4 pt-[6vh]" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-labelledby="pick-title" className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl bg-white shadow-xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <div>
            <h2 id="pick-title" className="text-base font-semibold">Subcategory for {what}</h2>
            <p className="text-xs text-slate-600">
              {fmt(target.count)} business(es). {target.current
                ? <>Now: {groupName.get(d.items.find((i) => i.id === target.current)?.group_id ?? "")} › {d.items.find((i) => i.id === target.current)?.name ?? target.current}</>
                : "No subcategory yet."}
            </p>
          </div>
          <button onClick={onClose} aria-label="Close" className="rounded p-1 text-slate-500 hover:bg-slate-100">
            <svg viewBox="0 0 20 20" className="h-5 w-5" aria-hidden="true"><path d="M5 5l10 10M15 5L5 15" stroke="currentColor" strokeWidth="2" /></svg>
          </button>
        </div>

        <div className="space-y-3 overflow-auto px-4 py-3">
          {suggestions.length > 0 && (
            <div>
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Suggestions</div>
              <div className="flex flex-wrap gap-1.5">
                {suggestions.map((i) => (
                  <button key={i.id} onClick={() => choose(i)}
                    className={`rounded-md border px-2 py-1 text-left text-[13px] ${chosen?.id === i.id ? "border-blue-600 bg-blue-50 text-blue-900" : "border-slate-300 bg-white hover:border-slate-400"}`}>
                    {i.name} <span className="text-[11px] text-slate-400">{i.id}</span>
                    <span className="block text-[11px] text-slate-500">{groupName.get(i.group_id)}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          <div>
            <label htmlFor="pick-q" className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Find (name or keyword) or browse the Business Categories</label>
            <input id="pick-q" ref={inputRef} type="search" value={q} onChange={(e) => setQ(e.target.value)}
              placeholder="e.g. clinic, therapist, cafe" className="min-h-8 w-full rounded-md border border-slate-300 px-2 text-sm" />
          </div>
          <div className="max-h-[42vh] overflow-auto rounded-lg border border-slate-200">
            {needle.length >= 2 ? <>
              {foundGroups.map(groupRow)}
              {found.slice(0, 150).map((i) => itemRow(i, true))}
              {found.length === 0 && foundGroups.length === 0 && <div className="px-3 py-4 text-center text-sm text-slate-500">Nothing matches: browse instead, or add a new subcategory.</div>}
              {found.length > 150 && <div className="px-3 py-2 text-xs text-slate-500">{fmt(found.length)} found, showing 150: type more.</div>}
            </> : d.groups.map(groupRow)}
          </div>
        </div>

        <div className="border-t border-slate-200 bg-slate-50 px-4 py-3">
          {newIn ? (
            <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (newName.trim().length >= 2) onCreate(newIn, newName); }}>
              <span className="text-[13px] text-slate-700">New subcategory in <b>{groupName.get(newIn)}</b>:</span>
              <label className="sr-only" htmlFor="new-name">Name of the new subcategory</label>
              <input id="new-name" value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={80} autoFocus
                className="min-h-8 w-64 rounded-md border border-slate-300 px-2 text-sm" />
              <div className="ml-auto flex gap-2">
                <button type="button" onClick={() => setNewIn(null)} className="min-h-8 px-2 text-sm text-slate-600 hover:underline">Cancel</button>
                <button type="submit" disabled={busy || newName.trim().length < 2}
                  className="min-h-8 rounded-md bg-blue-700 px-3 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50">
                  {busy ? "Saving…" : "Create and use"}</button>
              </div>
              <p className="w-full text-xs text-slate-500">It gets the next G number and itself as keyword (shown on the Category list page).</p>
            </form>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[13px] text-slate-700">
                {chosen ? <>Use <b>{groupName.get(chosen.group_id)} › {chosen.name}</b> ({chosen.id}).{" "}
                  {target.kind === "google" ? "Every business with this Google name gets it." : "Its Google businesses without a subcategory get it."}</>
                  : "Pick a subcategory, or “+ New here” to add one."}
              </span>
              <div className="ml-auto flex gap-2">
                <button onClick={onClose} className="min-h-8 px-2 text-sm text-slate-600 hover:underline">Cancel</button>
                <button onClick={() => chosen && onUse(chosen.id)} disabled={!chosen || busy}
                  className="min-h-8 rounded-md bg-blue-700 px-3 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50">
                  {busy ? "Saving…" : "Save"}</button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
