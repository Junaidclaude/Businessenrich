"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  applyCategories, createCategory, loadCategories, setGoogleCategory, setKeywordDefault,
} from "@/app/admin/categories/actions";
import {
  applyText, type ApplyResult, type GoogleCat, type KeywordCat, type PickTarget, type Suggestion, type TreeNode,
} from "@/lib/categories";

const fmt = (n: number) => n.toLocaleString("en-US");
const th = "sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-600";
const td = "border-b border-slate-100 px-3 py-1.5 align-middle";
const LEVEL = { 1: "Main", 2: "Sub", 3: "Category" } as const;

const METHOD: Record<string, { label: string; cls: string; title: string }> = {
  "admin choice": { label: "your choice", cls: "bg-indigo-50 text-indigo-700", title: "chosen on this page" },
  auto: { label: "auto · new", cls: "bg-amber-50 text-amber-800", title: "a new category made automatically from Google's name" },
  "keyword default": { label: "default", cls: "bg-slate-100 text-slate-600", title: "used for businesses found by this search word that have no better category" },
  "google map": { label: "auto", cls: "bg-emerald-50 text-emerald-700", title: "found in the Google category list" },
  "overture map": { label: "auto", cls: "bg-emerald-50 text-emerald-700", title: "the category Overture uses for this name" },
  "same name": { label: "auto", cls: "bg-emerald-50 text-emerald-700", title: "a category with exactly this name" },
};

// ------------------------------------------------------------------------------------------------ the structure
type Tree = {
  byKey: Map<string, TreeNode>;
  kids: Map<string, TreeNode[]>; // "" = Main categories
  total: Map<string, number>; // businesses in the node and everything under it
  byFinal: Map<string, TreeNode[]>;
  path: (key: string) => string;
};

function buildTree(nodes: TreeNode[]): Tree {
  const byKey = new Map(nodes.map((n) => [n.key, n]));
  const kids = new Map<string, TreeNode[]>();
  const byFinal = new Map<string, TreeNode[]>();
  for (const n of nodes) {
    const p = n.parent && byKey.has(n.parent) ? n.parent : "";
    (kids.get(p) ?? kids.set(p, []).get(p)!).push(n);
    if (n.final_id) (byFinal.get(n.final_id) ?? byFinal.set(n.final_id, []).get(n.final_id)!).push(n);
  }
  for (const list of kids.values()) list.sort((a, b) => a.name.localeCompare(b.name));
  const total = new Map<string, number>();
  const sum = (n: TreeNode): number => {
    const t = n.businesses + (kids.get(n.key) ?? []).reduce((s, k) => s + sum(k), 0);
    total.set(n.key, t);
    return t;
  };
  (kids.get("") ?? []).forEach(sum);
  const path = (key: string) => {
    const names: string[] = [];
    for (let n = byKey.get(key); n; n = n.parent ? byKey.get(n.parent) : undefined) names.unshift(n.name);
    return names.join(" › ");
  };
  return { byKey, kids, total, byFinal, path };
}

/** the first node that is this category (Google list first) */
const nodeOf = (t: Tree, final_id: string | null) => (final_id ? t.byFinal.get(final_id)?.[0] : undefined);

type Props = { initialGoogle: GoogleCat[]; initialKeywords: KeywordCat[]; initialTree: TreeNode[] };

export default function CategoriesClient({ initialGoogle, initialKeywords, initialTree }: Props) {
  const [google, setGoogle] = useState(initialGoogle);
  const [keywords, setKeywords] = useState(initialKeywords);
  const [nodes, setNodes] = useState(initialTree);
  const tree = useMemo(() => buildTree(nodes), [nodes]);
  const [show, setShow] = useState<"todo" | "all">("all");
  const [pick, setPick] = useState<{ target: PickTarget; suggestions: Suggestion[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function reload(result?: ApplyResult) {
    const r = await loadCategories();
    if (r.error) setError(r.error);
    if (r.data) { setGoogle(r.data.google); setKeywords(r.data.keywords); setNodes(r.data.tree); }
    if (result) setMsg(applyText(result));
  }

  async function act(work: () => Promise<{ data?: ApplyResult; error?: string }>): Promise<boolean> {
    setBusy(true); setError(null); setMsg(null);
    try {
      const r = await work();
      if (r.error) { setError(r.error); return false; }
      setPick(null);
      await reload(r.data);
      return true;
    } finally {
      setBusy(false);
    }
  }

  // Google names (and own search words) per category id, for the structure
  const namesOf = useMemo(() => {
    const m = new Map<string, { label: string; count: number; open: () => void }[]>();
    const add = (id: string | null, label: string, count: number, open: () => void) => {
      if (id) (m.get(id) ?? m.set(id, []).get(id)!).push({ label, count, open });
    };
    for (const g of google) add(g.final_id, g.google_category, g.businesses, () => setPick({
      target: { kind: "google", text: g.google_category, count: g.businesses, current: g.final_id }, suggestions: g.suggestions }));
    for (const k of keywords) add(k.default_category_id, `“${k.keyword}” (search word)`, k.businesses, () => setPick({
      target: { kind: "keyword", id: k.keyword_id, text: k.keyword, count: k.businesses, current: k.default_category_id }, suggestions: k.suggestions }));
    return m;
  }, [google, keywords]);

  type Row = { key: string; kind: "google" | "keyword"; text: string; businesses: number; noCat: number;
               final_id: string | null; method: string | null; open: () => void };
  const rows: Row[] = [
    ...keywords.map((k) => ({
      key: `k:${k.keyword_id}`, kind: "keyword" as const, text: k.keyword, businesses: k.businesses, noCat: k.no_category,
      final_id: k.default_category_id, method: k.default_category_id ? "keyword default" : null,
      open: () => setPick({ target: { kind: "keyword", id: k.keyword_id, text: k.keyword, count: k.businesses, current: k.default_category_id }, suggestions: k.suggestions }),
    })),
    ...google.map((g) => ({
      key: `g:${g.google_category}`, kind: "google" as const, text: g.google_category, businesses: g.businesses, noCat: g.no_category,
      final_id: g.final_id, method: g.method,
      open: () => setPick({ target: { kind: "google", text: g.google_category, count: g.businesses, current: g.final_id }, suggestions: g.suggestions }),
    })),
  ];
  const todo = rows.filter((r) => !r.final_id);
  const shown = show === "todo" ? todo : rows;

  return (
    <div className="space-y-4">
      {error && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700" role="alert">
          {error} <button className="ml-2 underline" onClick={() => setError(null)}>close</button>
        </div>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1 text-[13px] text-slate-700">
            <div className="text-sm font-semibold text-slate-900">Automatic — nobody has to choose</div>
            <div>
              What Google says → the same category if we have it → else a <b>new category with Google&apos;s name</b> in
              the right Sub (where Overture put these businesses, or where the words fit) → else in the right Main → else
              a new Main.
            </div>
            <div className="text-xs text-slate-500">
              Each business: the category we searched for, else its Google category, else the default of the search word.
              A category Overture already gave is never changed. Runs after every Google run; you can still change any row.
            </div>
          </div>
          <div className="flex flex-col items-end gap-1">
            <button onClick={() => act(applyCategories)} disabled={busy}
              className="min-h-8 rounded-md border border-slate-300 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              {busy ? "Working…" : "Run now"}
            </button>
            <span className="text-xs text-slate-500" aria-live="polite">{msg ?? "the engine also runs it after each Google run"}</span>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold">What Google calls it → our category</h2>
            <p className="text-xs text-slate-600">
              Filled automatically. Change a row only if you want something else (your choice always wins).
            </p>
          </div>
          <div className="inline-flex overflow-hidden rounded-md border border-slate-300 text-sm" role="group" aria-label="Show">
            {([["todo", `Not placed (${todo.length})`], ["all", `All (${rows.length})`]] as const).map(([v, label]) => (
              <button key={v} onClick={() => setShow(v)} aria-pressed={show === v}
                className={`min-h-8 px-3 ${show === v ? "bg-slate-800 text-white" : "bg-white text-slate-700 hover:bg-slate-50"}`}>{label}</button>
            ))}
          </div>
        </div>
        <div className="max-h-[480px] overflow-auto rounded-lg border border-slate-200">
          <table className="w-full min-w-[820px] border-separate border-spacing-0 text-[13px]">
            <thead><tr>
              <th scope="col" className={th}>Google says</th>
              <th scope="col" className={`${th} w-28 text-right`}>Businesses</th>
              <th scope="col" className={`${th} w-36 text-right`}>Without category</th>
              <th scope="col" className={th}>Our category</th>
              <th scope="col" className={`${th} w-24`}><span className="sr-only">Action</span></th>
            </tr></thead>
            <tbody>
              {shown.length === 0 && (
                <tr><td colSpan={5} className="px-3 py-6 text-center text-slate-500">Everything has one of our categories.</td></tr>
              )}
              {shown.map((r) => {
                const n = nodeOf(tree, r.final_id);
                const m = r.method ? METHOD[r.method] : null;
                return (
                  <tr key={r.key}>
                    <td className={`${td} font-medium`}>
                      {r.text}
                      {r.kind === "keyword" && <span className="ml-1.5 rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-normal text-amber-800"
                        title="your own search word, not a category: used for businesses found by it that have nothing better">search word</span>}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{fmt(r.businesses)}</td>
                    <td className={`${td} text-right tabular-nums ${r.noCat ? "text-orange-800" : "text-slate-500"}`}>{fmt(r.noCat)}</td>
                    <td className={td}>
                      {r.final_id ? (
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="text-slate-500">{n ? tree.path(n.key).split(" › ").slice(0, -1).join(" › ") : ""}{n && n.level > 1 ? " › " : ""}</span>
                          <span className="text-slate-900">{n?.name ?? r.final_id}</span>
                          {m && <span title={m.title} className={`rounded px-1.5 py-0.5 text-[11px] ${m.cls}`}>{m.label}</span>}
                        </span>
                      ) : r.kind === "keyword" ? <span className="text-orange-800">no default yet</span>
                        : <span className="text-orange-800" title="has digits or is too long: looks like an address, not a category">not a category</span>}
                    </td>
                    <td className={td}>
                      <button className="text-sm text-blue-700 hover:underline" onClick={r.open}>{r.final_id ? "Change" : "Choose"}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <Structure tree={tree} namesOf={namesOf} />

      {pick && (
        <Picker tree={tree} target={pick.target} suggestions={pick.suggestions} busy={busy} onClose={() => setPick(null)}
          onUse={(final_id) => act(() => pick.target.kind === "google"
            ? setGoogleCategory(pick.target.text, final_id)
            : setKeywordDefault(pick.target.id, final_id))}
          onCreate={(parentKey, name) => act(() => createCategory(parentKey, name, pick.target))} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ structure card
function Structure({ tree, namesOf }: {
  tree: Tree; namesOf: Map<string, { label: string; count: number; open: () => void }[]>;
}) {
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const toggle = (k: string) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const stats = useMemo(() => countTree(tree), [tree]);

  const flat: { node: TreeNode; depth: number }[] = [];
  let found = 0;
  if (needle.length >= 2) {
    for (const n of tree.byKey.values()) if (n.name.toLowerCase().includes(needle)) flat.push({ node: n, depth: 0 });
    found = flat.length;
    flat.sort((a, b) => a.node.level - b.node.level || a.node.name.localeCompare(b.node.name)).splice(150);
  } else {
    const walk = (list: TreeNode[], depth: number) => list.forEach((n) => {
      flat.push({ node: n, depth });
      if (open.has(n.key)) walk(tree.kids.get(n.key) ?? [], depth + 1);
    });
    walk(tree.kids.get("") ?? [], 0);
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Category structure</h2>
          <p className="text-xs text-slate-600">
            One list: Main › Sub › Category (Google&apos;s and Overture&apos;s categories together). Grey names show
            what Google calls it.
          </p>
        </div>
        <div>
          <label className="sr-only" htmlFor="tree-q">Find a category</label>
          <input id="tree-q" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a category"
            className="min-h-8 w-64 rounded-md border border-slate-300 px-2 text-sm" />
        </div>
      </div>
      <TreeTotals stats={stats} />
      {needle.length >= 2 && (
        <p className="mb-1 text-xs text-slate-500" aria-live="polite">
          {fmt(found)} found{found > 150 ? " — showing the first 150" : ""}</p>
      )}
      <div className="max-h-[620px] overflow-auto rounded-lg border border-slate-200">
        <table className="w-full min-w-[760px] border-separate border-spacing-0 text-[13px]">
          <thead><tr>
            <th scope="col" className={th}>Category</th>
            <th scope="col" className={`${th} w-32 text-right`}>Businesses</th>
          </tr></thead>
          <tbody>
            {flat.length === 0 && <tr><td colSpan={2} className="px-3 py-6 text-center text-slate-500">Nothing matches.</td></tr>}
            {flat.map(({ node: n, depth }) => {
              const kids = tree.kids.get(n.key)?.length ?? 0;
              const names = n.final_id ? namesOf.get(n.final_id) ?? [] : [];
              const total = tree.total.get(n.key) ?? 0;
              return (
                <tr key={n.key}>
                  <td className={td}>
                    <div className="flex flex-wrap items-center gap-1.5" style={{ paddingLeft: depth * 22 }}>
                      {needle.length < 2 && (kids
                        ? <button onClick={() => toggle(n.key)} aria-expanded={open.has(n.key)} aria-label={`${open.has(n.key) ? "Close" : "Open"} ${n.name}`}
                            className="flex h-6 w-6 items-center justify-center rounded text-slate-500 hover:bg-slate-100">
                            <svg viewBox="0 0 20 20" className={`h-3.5 w-3.5 transition-transform ${open.has(n.key) ? "rotate-90" : ""}`} aria-hidden="true">
                              <path d="M7 5l6 5-6 5" fill="none" stroke="currentColor" strokeWidth="2" /></svg>
                          </button>
                        : <span className="w-6" />)}
                      <span className={n.level === 1 ? "font-semibold" : n.level === 2 ? "font-medium" : ""}>{n.name}</span>
                      {needle.length >= 2 && n.level > 1 && <span className="text-xs text-slate-400">in {tree.path(n.key).split(" › ").slice(0, -1).join(" › ")}</span>}
                      {kids > 0 && <span className="text-xs text-slate-400">{kids}</span>}
                      {names.map((x) => (
                        <button key={x.label} onClick={x.open} title="what Google calls it — click to change"
                          className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600 hover:border-slate-400">
                          {x.label} · {fmt(x.count)}</button>
                      ))}
                    </div>
                  </td>
                  <td className={`${td} text-right tabular-nums ${total ? "text-slate-700" : "text-slate-300"}`}>{fmt(total)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ totals
type TreeStats = { levels: { level: 1 | 2 | 3; categories: number }[]; categories: number };

/** counted from the loaded structure, so it changes with every reload (new category, run, change) */
function countTree(tree: Tree): TreeStats {
  const levels = ([1, 2, 3] as const).map((level) => ({ level, categories: 0 }));
  const seen = new Set<string>(); // a category is counted once
  for (const n of tree.byKey.values()) {
    const id = n.final_id ?? n.key;
    if (seen.has(id)) continue;
    seen.add(id);
    levels[n.level - 1].categories++;
  }
  return { levels, categories: seen.size };
}

function TreeTotals({ stats }: { stats: TreeStats }) {
  const head = `${th} text-right`;
  const cell = "px-3 py-2 text-right tabular-nums";
  return (
    <div className="mb-3 overflow-auto rounded-lg border border-slate-200">
      <table className="w-full min-w-[520px] border-separate border-spacing-0 text-[13px]">
        <caption className="sr-only">How many categories the structure has</caption>
        <thead><tr>
          <th scope="col" className={th}><span className="sr-only">What</span></th>
          <th scope="col" className={head}>Main</th>
          <th scope="col" className={head}>Sub</th>
          <th scope="col" className={head}>Category</th>
          <th scope="col" className={head}>Total</th>
        </tr></thead>
        <tbody>
          <tr>
            <th scope="row" className="px-3 py-2 text-left font-medium text-slate-700">Categories</th>
            {stats.levels.map((l) => <td key={l.level} className={cell}>{fmt(l.categories)}</td>)}
            <td className={`${cell} text-base font-semibold text-slate-900`}>{fmt(stats.categories)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ picker (dialog)
function Picker({ tree, target, suggestions, busy, onClose, onUse, onCreate }: {
  tree: Tree; target: PickTarget; suggestions: Suggestion[]; busy: boolean; onClose: () => void;
  onUse: (final_id: string) => Promise<boolean>; onCreate: (parentKey: string, name: string) => Promise<boolean>;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<Set<string>>(() => {
    const s = new Set<string>(); // open the way to the current category
    for (let n = nodeOf(tree, target.current); n?.parent; n = tree.byKey.get(n.parent)) s.add(n.parent);
    return s;
  });
  const [chosen, setChosen] = useState<TreeNode | null>(null);
  const [newUnder, setNewUnder] = useState<TreeNode | null>(null);
  const [newName, setNewName] = useState(target.text.replace(/^\w/, (c) => c.toUpperCase()));
  const inputRef = useRef<HTMLInputElement>(null);
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; }, [onClose]);

  useEffect(() => { // once: focus the search box, Escape closes
    inputRef.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") closeRef.current(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, []);

  const needle = q.trim().toLowerCase();
  const toggle = (k: string) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const list: { node: TreeNode; depth: number }[] = [];
  if (needle.length >= 2) {
    for (const n of tree.byKey.values()) if (n.name.toLowerCase().includes(needle)) list.push({ node: n, depth: 0 });
    list.sort((a, b) => a.node.level - b.node.level || a.node.name.localeCompare(b.node.name)).splice(100);
  } else {
    const walk = (xs: TreeNode[], depth: number) => xs.forEach((n) => {
      list.push({ node: n, depth });
      if (open.has(n.key)) walk(tree.kids.get(n.key) ?? [], depth + 1);
    });
    walk(tree.kids.get("") ?? [], 0);
  }
  const what = target.kind === "google" ? `Google category “${target.text}”` : `search word “${target.text}”`;
  const choose = (n: TreeNode) => { setChosen(n); setNewUnder(null); };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/40 p-4 pt-[6vh]" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-labelledby="pick-title"
        className="flex max-h-[88vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl bg-white shadow-xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <div>
            <h2 id="pick-title" className="text-base font-semibold">Our category for {what}</h2>
            <p className="text-xs text-slate-600">
              {fmt(target.count)} business(es).{" "}
              {target.current ? <>Now: {tree.path(nodeOf(tree, target.current)?.key ?? "") || target.current}</> : "No category yet."}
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
                {suggestions.map((s) => {
                  const n = nodeOf(tree, s.final_id);
                  if (!n) return null;
                  return (
                    <button key={s.final_id} onClick={() => choose(n)} title={tree.path(n.key)}
                      className={`rounded-md border px-2 py-1 text-left text-[13px] ${chosen?.key === n.key ? "border-blue-600 bg-blue-50 text-blue-900" : "border-slate-300 bg-white hover:border-slate-400"}`}>
                      {n.name}<span className="block text-[11px] text-slate-500">{s.why}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <label htmlFor="pick-q" className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Find or browse — use a category, a Main / Sub category, or add a new one inside it</label>
            <input id="pick-q" ref={inputRef} type="search" value={q} onChange={(e) => setQ(e.target.value)}
              placeholder="e.g. mental, clinic, therapist" className="min-h-8 w-full rounded-md border border-slate-300 px-2 text-sm" />
          </div>

          <div className="max-h-[42vh] overflow-auto rounded-lg border border-slate-200">
            {list.length === 0 && <div className="px-3 py-4 text-center text-sm text-slate-500">Nothing matches — browse the list instead.</div>}
            {list.map(({ node: n, depth }) => {
              const kids = tree.kids.get(n.key)?.length ?? 0;
              const isNow = !!n.final_id && n.final_id === target.current;
              return (
                <div key={n.key} className={`flex items-center gap-2 border-b border-slate-100 px-2 py-1 text-[13px] ${chosen?.key === n.key ? "bg-blue-50" : ""}`}>
                  <div className="flex min-w-0 flex-1 items-center gap-1.5" style={{ paddingLeft: depth * 20 }}>
                    {needle.length < 2 && (kids
                      ? <button onClick={() => toggle(n.key)} aria-expanded={open.has(n.key)} aria-label={`${open.has(n.key) ? "Close" : "Open"} ${n.name}`}
                          className="flex h-6 w-6 flex-none items-center justify-center rounded text-slate-500 hover:bg-slate-100">
                          <svg viewBox="0 0 20 20" className={`h-3.5 w-3.5 transition-transform ${open.has(n.key) ? "rotate-90" : ""}`} aria-hidden="true">
                            <path d="M7 5l6 5-6 5" fill="none" stroke="currentColor" strokeWidth="2" /></svg>
                        </button>
                      : <span className="w-6 flex-none" />)}
                    <span className={`truncate ${n.level === 1 ? "font-semibold" : n.level === 2 ? "font-medium" : ""}`}>{n.name}</span>
                    <span className="flex-none text-[11px] text-slate-400">{LEVEL[n.level]}</span>
                    {needle.length >= 2 && n.level > 1 && <span className="truncate text-[11px] text-slate-400">in {tree.path(n.key).split(" › ").slice(0, -1).join(" › ")}</span>}
                    {isNow && <span className="flex-none rounded bg-slate-100 px-1.5 text-[11px] text-slate-600">now</span>}
                  </div>
                  {n.level < 3 && (
                    <button onClick={() => { setNewUnder(n); setChosen(null); }}
                      className="flex-none rounded px-1.5 py-0.5 text-xs text-slate-600 hover:bg-slate-100" title={`add a new category inside ${n.name}`}>+ New here</button>
                  )}
                  <button onClick={() => choose(n)} disabled={!n.final_id || isNow}
                    className="flex-none rounded border border-slate-300 px-2 py-0.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40">Use</button>
                </div>
              );
            })}
          </div>
        </div>

        <div className="border-t border-slate-200 bg-slate-50 px-4 py-3">
          {newUnder ? (
            <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (newName.trim().length >= 2) void onCreate(newUnder.key, newName); }}>
              <span className="text-[13px] text-slate-700">New category in <b>{tree.path(newUnder.key)}</b>:</span>
              <label className="sr-only" htmlFor="new-name">Name of the new category</label>
              <input id="new-name" value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={80} autoFocus
                className="min-h-8 w-64 rounded-md border border-slate-300 px-2 text-sm" />
              <div className="ml-auto flex gap-2">
                <button type="button" onClick={() => setNewUnder(null)} className="min-h-8 px-2 text-sm text-slate-600 hover:underline">Cancel</button>
                <button type="submit" disabled={busy || newName.trim().length < 2}
                  className="min-h-8 rounded-md bg-blue-700 px-3 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-50">
                  {busy ? "Saving…" : "Create and use"}</button>
              </div>
              <p className="w-full text-xs text-slate-500">Google can be searched for it later, like every category.</p>
            </form>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[13px] text-slate-700">
                {chosen ? <>Use <b>{tree.path(chosen.key)}</b>{chosen.level === 1 ? " (a Main category)" : chosen.level === 2 ? " (a Sub category)" : ""}.
                  {" "}Businesses with no category, or with one from this choice, are updated.</>
                  : "Pick a category, or “+ New here” to add one."}
              </span>
              <div className="ml-auto flex gap-2">
                <button onClick={onClose} className="min-h-8 px-2 text-sm text-slate-600 hover:underline">Cancel</button>
                <button onClick={() => chosen?.final_id && void onUse(chosen.final_id)} disabled={!chosen?.final_id || busy}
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
