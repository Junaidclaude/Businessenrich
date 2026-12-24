"use client";

import { useRouter } from "next/navigation";
import { Fragment, useEffect, useMemo, useRef, useState, useTransition } from "react";
import {
  loadFooter, loadKeywordChildren, loadKeywordTree, loadPlaceKeywords, loadPlacePage, loadPlaceTree, refreshCounts, saveSelection,
  searchKeywords, searchPlaces, setPriority, type PlaceKw,
} from "@/app/admin/collect/actions";
import CollectRun from "@/components/admin/CollectRun";
import {
  LOC_PAGE, areaName, barW, fmt, kwIdOf, locIdOf, noTicks, pct, priorityChoice,
  type Collector, type Footer, type KwNode, type KwTree, type OpenKw, type PlaceCount, type PlaceNode, type PlaceTree,
  type PriorityChoice, type Selection,
} from "@/lib/collect";

// Collect page, client side. Two lazy trees in one card, like the old collector:
//   tick keywords -> the Places list counts only those keywords; tick places -> the Keywords list counts only those.
//   Nothing ticked in a list = all of it. In "Only what I pick" mode the ticks are also what gets collected.
// Ticks are saved by themselves (a moment after the last click). Old numbers stay on screen while new ones load.

const ONLINE_MS = 2 * 60 * 1000; // a team app seen in the last 2 minutes = online (same rule as collect_footer)
const RELOAD_MS = 300, SAVE_MS = 700;

export default function CollectClient({
  initialSelection, initialKw, initialPlaces, initialFooter, initialKwNames, placeCounts, collectors, release,
}: {
  initialSelection: Selection; initialKw: KwTree; initialPlaces: PlaceTree; initialFooter: Footer | null;
  initialKwNames: Record<string, string>; placeCounts: PlaceCount[]; collectors: Collector[]; release: string | null;
}) {
  const router = useRouter();
  const [refreshing, startRefresh] = useTransition();
  const [error, setError] = useState<string | null>(null);

  // ---------------------------------------------------------------- selection (mode + ticks), saved by itself
  const [sel, setSel] = useState<Selection>(initialSelection);
  const [kwNames, setKwNames] = useState(initialKwNames);
  const [footer, setFooter] = useState<Footer | null>(initialFooter);
  const [saveState, setSaveState] = useState<"saved" | "saving" | "error">("saved");
  const kwScope = useMemo(() => ({ cats: sel.cats, subs: sel.subs, ids: sel.ids }), [sel.cats, sel.subs, sel.ids]);
  const plScope = useMemo(() => ({ states: sel.states, locIds: sel.locIds }), [sel.states, sel.locIds]);
  const kwSig = JSON.stringify(kwScope), plSig = JSON.stringify(plScope), selSig = JSON.stringify(sel);
  const none = noTicks(sel);

  // ---------------------------------------------------------------- keyword tree
  const [kwTree, setKwTree] = useState<KwTree>(initialKw);
  const [kwOpen, setKwOpen] = useState<OpenKw[]>([]);
  const [kwWait, setKwWait] = useState<Set<string>>(new Set());
  const [kwBusy, setKwBusy] = useState(false);
  const [kwQ, setKwQ] = useState("");
  const [kwFound, setKwFound] = useState<KwNode[] | null>(null);

  // ---------------------------------------------------------------- places tree
  const [plTree, setPlTree] = useState<PlaceTree>(initialPlaces);
  const [plOpen, setPlOpen] = useState<string[]>([]);
  const [plWait, setPlWait] = useState<Set<string>>(new Set());
  const [plBusy, setPlBusy] = useState(false);
  const [plQ, setPlQ] = useState("");
  const [plFound, setPlFound] = useState<PlaceNode[] | null>(null);

  // one place opened: each ticked keyword's status there (reloaded when the keyword ticks change)
  type PlKw = { rows: PlaceKw[]; total: number; all: boolean } | "loading" | { error: string };
  const [plKw, setPlKw] = useState<Record<string, PlKw>>({});
  useEffect(() => { setPlKw({}); }, [kwSig]);
  async function togglePlKw(n: PlaceNode) {
    const k = n.node_key;
    if (plKw[k]) { setPlKw((m) => { const c = { ...m }; delete c[k]; return c; }); return; }
    setPlKw((m) => ({ ...m, [k]: "loading" }));
    const r = await loadPlaceKeywords(Number(k.replace(/^loc:/, "")), kwScope);
    setPlKw((m) => (k in m ? { ...m, [k]: r.error ? { error: r.error } : r.data! } : m));
  }

  const flag = (set: Set<string>, key: string, on: boolean) => { const n = new Set(set); if (on) n.add(key); else n.delete(key); return n; };
  const latest = useRef({ kw: 0, pl: 0, save: 0 });
  const isOpenKw = (k: string) => kwOpen.some((o) => o.key === k);

  // open / close one node (children are loaded once, then kept until the ticks change)
  async function toggleKw(n: KwNode) {
    if (isOpenKw(n.node_key)) { setKwOpen((o) => o.filter((x) => x.key !== n.node_key)); return; }
    const node: OpenKw = { key: n.node_key, kind: n.node_kind };
    if (!kwTree.kids[n.node_key]) {
      setKwWait((s) => flag(s, n.node_key, true));
      const r = await loadKeywordChildren(node, plScope);
      setKwWait((s) => flag(s, n.node_key, false));
      if (r.error) { setError(r.error); return; }
      setKwTree((t) => ({ ...t, kids: { ...t.kids, [n.node_key]: r.data ?? [] } }));
    }
    setKwOpen((o) => [...o, node]);
  }
  async function togglePl(n: PlaceNode) {
    if (plOpen.includes(n.node_key)) { setPlOpen((o) => o.filter((x) => x !== n.node_key)); return; }
    if (!plTree.kids[n.node_key]) {
      setPlWait((s) => flag(s, n.node_key, true));
      const r = await loadPlacePage(n.node_key, kwScope, 0);
      setPlWait((s) => flag(s, n.node_key, false));
      if (r.error) { setError(r.error); return; }
      setPlTree((t) => ({ ...t, kids: { ...t.kids, [n.node_key]: r.data ?? [] } }));
    }
    setPlOpen((o) => [...o, n.node_key]);
  }
  async function morePl(key: string) {
    setPlWait((s) => flag(s, key, true));
    const r = await loadPlacePage(key, kwScope, plTree.kids[key]?.length ?? 0);
    setPlWait((s) => flag(s, key, false));
    if (r.error) { setError(r.error); return; }
    setPlTree((t) => ({ ...t, kids: { ...t.kids, [key]: [...(t.kids[key] ?? []), ...(r.data ?? [])] } }));
  }

  // keyword numbers again (categories, every open node, search results): after a place tick or a priority change
  async function reloadKw() {
    const id = ++latest.current.kw;
    const staleKw = new Set(Object.keys(kwTree.kids)); // loaded before this change; nodes opened later are fresh
    setKwBusy(true);
    const open = kwOpen.filter((o) => o.kind !== "keyword");
    const [tree, found] = await Promise.all([loadKeywordTree(open, plScope), kwFound ? searchKeywords(kwQ, plScope) : null]);
    if (id !== latest.current.kw) return;
    setKwBusy(false);
    if (tree.error || found?.error) { setError(tree.error ?? found?.error ?? null); return; }
    setKwTree((cur) => ({ roots: tree.data!.roots, kids: { ...freshOnly(cur.kids, staleKw), ...tree.data!.kids } }));
    if (found) setKwFound(found.data ?? []);
  }
  const firstKw = useRef(true);
  useEffect(() => {
    if (firstKw.current) { firstKw.current = false; return; }
    setKwBusy(true);
    const t = setTimeout(reloadKw, RELOAD_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plSig]);

  // Priority dropdown: High runs first, Paused is not collected. A category / subcategory sets all its keywords.
  const [prioWait, setPrioWait] = useState<string | null>(null);
  async function choosePriority(n: KwNode, choice: PriorityChoice) {
    if (n.node_kind !== "keyword" && !window.confirm(
      `Set ${choice.toUpperCase()} for all ${fmt(n.leaves)} keyword(s) in “${n.label}”?`)) return;
    setPrioWait(n.node_key);
    const r = await setPriority({ key: n.node_key, kind: n.node_kind }, choice);
    setPrioWait(null);
    if (r.error) { setError(r.error); return; }
    setPlNonce((x) => x + 1);
    await reloadKw();
    const f = await loadFooter(sel); // a paused keyword has nothing to do: the footer changes too
    if (f.error) setError(f.error); else setFooter(f.data ?? null);
  }

  // ticked keywords changed (or a keyword was paused / resumed) -> place numbers again
  const [plNonce, setPlNonce] = useState(0);
  const firstPl = useRef(true);
  useEffect(() => {
    if (firstPl.current) { firstPl.current = false; return; }
    const id = ++latest.current.pl;
    const stalePl = new Set(Object.keys(plTree.kids));
    setPlBusy(true);
    const t = setTimeout(async () => {
      const open = plOpen.map((k) => ({ key: k, count: plTree.kids[k]?.length ?? LOC_PAGE }));
      const [tree, found] = await Promise.all([loadPlaceTree(open, kwScope), plFound ? searchPlaces(plQ, kwScope) : null]);
      if (id !== latest.current.pl) return;
      setPlBusy(false);
      if (tree.error || found?.error) { setError(tree.error ?? found?.error ?? null); return; }
      setPlTree((cur) => ({ roots: tree.data!.roots, kids: { ...freshOnly(cur.kids, stalePl), ...tree.data!.kids } }));
      if (found) setPlFound(found.data ?? []);
    }, RELOAD_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kwSig, plNonce]);

  // any change of mode / ticks -> save (a moment after the last click) and re-count the footer
  const firstSave = useRef(true);
  useEffect(() => {
    if (firstSave.current) { firstSave.current = false; return; }
    const id = ++latest.current.save;
    setSaveState("saving");
    const t = setTimeout(async () => {
      const [s, f] = await Promise.all([saveSelection(sel), loadFooter(sel)]);
      if (id !== latest.current.save) return;
      if (s.error) { setSaveState("error"); setError(s.error); } else setSaveState("saved");
      if (f.error) setError(f.error); else setFooter(f.data ?? null);
    }, SAVE_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selSig]);

  // searches (typed text, a short pause, then one request)
  useEffect(() => {
    const q = kwQ.trim();
    if (!q) { setKwFound(null); return; }
    const t = setTimeout(async () => {
      const r = await searchKeywords(q, plScope);
      if (r.error) setError(r.error); else setKwFound(r.data ?? []);
    }, RELOAD_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kwQ]);
  useEffect(() => {
    const q = plQ.trim();
    if (!q) { setPlFound(null); return; }
    const t = setTimeout(async () => {
      const r = await searchPlaces(q, kwScope);
      if (r.error) setError(r.error); else setPlFound(r.data ?? []);
    }, RELOAD_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plQ]);

  // ---------------------------------------------------------------- ticks
  const kwTicked = (n: KwNode) => n.node_kind === "category" ? sel.cats.includes(n.node_key)
    : n.node_kind === "subcategory" ? sel.subs.includes(n.node_key) : sel.ids.includes(kwIdOf(n.node_key) ?? -1);
  function tickKw(n: KwNode) {
    const on = !kwTicked(n);
    const tog = <T,>(xs: T[], x: T) => (on ? [...xs, x] : xs.filter((y) => y !== x));
    if (n.node_kind === "keyword") {
      const id = kwIdOf(n.node_key);
      if (id === null) return;
      setKwNames((m) => ({ ...m, [String(id)]: n.label }));
      setSel((s) => ({ ...s, ids: tog(s.ids, id) }));
    } else if (n.node_kind === "category") setSel((s) => ({ ...s, cats: tog(s.cats, n.node_key) }));
    else setSel((s) => ({ ...s, subs: tog(s.subs, n.node_key) }));
  }
  const plTicked = (n: PlaceNode) => n.level === "location" ? sel.locIds.includes(locIdOf(n.node_key)) : sel.states.includes(n.node_key);
  function tickPl(n: PlaceNode) {
    const on = !plTicked(n);
    if (n.level === "location") {
      const id = locIdOf(n.node_key);
      setSel((s) => ({ ...s, locIds: on ? [...s.locIds, id] : s.locIds.filter((x) => x !== id) }));
    } else setSel((s) => ({ ...s, states: on ? [...s.states, n.node_key] : s.states.filter((x) => x !== n.node_key) }));
  }

  function refresh() {
    setError(null);
    startRefresh(async () => {
      const r = await refreshCounts();
      if (r.error) { setError(r.error); return; }
      const [k, p, f] = await Promise.all([
        loadKeywordTree(kwOpen.filter((o) => o.kind !== "keyword"), plScope),
        loadPlaceTree(plOpen.map((key) => ({ key, count: plTree.kids[key]?.length ?? LOC_PAGE })), kwScope),
        loadFooter(sel),
      ]);
      const bad = [k, p, f].find((x) => x.error);
      if (bad?.error) { setError(bad.error); return; }
      setKwTree(k.data!); setPlTree(p.data!); setFooter(f.data ?? null);
      router.refresh(); // Overture numbers and team apps come from the server
    });
  }

  // "x min ago" / clock time only in the browser (server and browser clocks differ: no hydration mismatch)
  const [now, setNow] = useState(0);
  useEffect(() => { setNow(Date.now()); const t = setInterval(() => setNow(Date.now()), 30000); return () => clearInterval(t); }, []);
  const online = now ? collectors.filter((c) => c.last_seen_at && now - new Date(c.last_seen_at).getTime() < ONLINE_MS) : [];

  // ---------------------------------------------------------------- rows
  type KwRow = { n: KwNode; depth: number; inherited: boolean };
  const kwRows: KwRow[] = [];
  const walkKw = (list: KwNode[], depth: number, inherited: boolean) => list.forEach((n) => {
    kwRows.push({ n, depth, inherited });
    if (n.has_children && isOpenKw(n.node_key) && kwTree.kids[n.node_key]) walkKw(kwTree.kids[n.node_key], depth + 1, inherited || kwTicked(n));
  });
  walkKw(kwFound ?? kwTree.roots, 0, false);

  type PlRow = { n: PlaceNode; depth: number; inherited: boolean } | { more: string; depth: number };
  const plRows: PlRow[] = [];
  const walkPl = (list: PlaceNode[], depth: number, inherited: boolean, parent: string | null) => {
    list.forEach((n) => {
      plRows.push({ n, depth, inherited });
      if (n.has_children && plOpen.includes(n.node_key) && plTree.kids[n.node_key]) walkPl(plTree.kids[n.node_key], depth + 1, inherited || plTicked(n), n.node_key);
    });
    if (parent && list.length > 0 && list.length % LOC_PAGE === 0) plRows.push({ more: parent, depth });
  };
  walkPl(plFound ?? plTree.roots, 0, false, null);

  const nKw = sel.cats.length + sel.subs.length + sel.ids.length, nPl = sel.states.length + sel.locIds.length;
  const scopeText = none.kw && none.place ? "all active keywords and places"
    : sel.mode === "picked" ? "only the ticked keywords and places are collected"
    : "ticks only filter these numbers; collecting goes through everything, most important first";
  const th = "sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-600";
  const td = "border-b border-slate-100 px-3 py-1 align-middle";

  return (
    <div className="space-y-4">
      {error && (
        <div role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">
          {error} <button className="ml-2 underline" onClick={() => setError(null)}>close</button>
        </div>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        {/* what to collect */}
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-2">
            <h2 className="text-base font-semibold">What to collect</h2>
            <fieldset className="flex flex-wrap gap-x-6 gap-y-1">
              <legend className="sr-only">What to collect</legend>
              {([["priority", "Most important first"], ["picked", "Only what I pick"]] as const).map(([m, label]) => (
                <label key={m} className="flex min-h-8 cursor-pointer items-center gap-2 text-sm">
                  <input type="radio" name="collect-mode" className="h-4 w-4 accent-blue-700" checked={sel.mode === m}
                    onChange={() => setSel((s) => ({ ...s, mode: m }))} /> {label}
                </label>
              ))}
            </fieldset>
            <p className="text-xs text-slate-600">Tick keywords and places. Nothing ticked in a list means all of it.</p>
          </div>
          <div className="flex items-center gap-3 text-xs text-slate-600">
            <span>Updated {footer?.counts_updated_at && now ? new Date(footer.counts_updated_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "…"}</span>
            <button onClick={refresh} disabled={refreshing} className="min-h-8 font-semibold text-blue-700 hover:underline disabled:opacity-50">
              {refreshing ? "Refreshing…" : "Refresh"}</button>
          </div>
        </div>

        {/* keywords */}
        <ListHead title="Keywords" ticked={nKw} busy={kwBusy} onClear={() => setSel((s) => ({ ...s, cats: [], subs: [], ids: [] }))}
          q={kwQ} setQ={setKwQ} placeholder="Find a keyword"
          note={none.place ? "counted for all places" : `counted for the ${nPl} ticked place(s)`} />
        <div className={`max-h-[430px] overflow-auto rounded-lg border border-slate-200 transition-opacity ${kwBusy ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[800px] border-separate border-spacing-0 text-[13px]">
            <thead><tr>
              <th scope="col" className={th}>Keyword</th>
              <th scope="col" className={`${th} w-36`}>Priority</th>
              <th scope="col" className={`${th} w-44`} title="done + covered by a nearby search (5 km)">Google searched</th>
              <th scope="col" className={`${th} w-32 text-right`}>To do</th>
              <th scope="col" className={`${th} w-36 text-right`} title="businesses already in the database">Businesses found</th>
            </tr></thead>
            <tbody>
              {kwRows.map(({ n, depth, inherited }) => (
                <tr key={`${n.node_key}~${depth}`} className={`hover:bg-slate-50 ${n.paused ? "text-slate-400" : ""}`}>
                  <td className={td}>
                    <div className="flex items-center gap-1.5" style={{ paddingLeft: depth * 22 }}>
                      {n.has_children
                        ? <Caret open={isOpenKw(n.node_key)} wait={kwWait.has(n.node_key)} label={n.label} onClick={() => toggleKw(n)} />
                        : <span className="w-6 flex-none" />}
                      <label className="flex min-h-8 cursor-pointer items-center gap-2">
                        <input type="checkbox" className="h-4 w-4 flex-none accent-blue-700" checked={inherited || kwTicked(n)} disabled={inherited}
                          title={inherited ? "included by the tick above" : undefined} onChange={() => tickKw(n)} />
                        <span className={n.node_kind === "category" ? "font-semibold" : n.node_kind === "subcategory" ? "font-medium" : ""}>
                          {n.label}{n.paused && <span className="font-normal"> (paused)</span>}
                          {n.node_kind !== "category" && n.source === "overture" &&
                            <span className="ml-1.5 rounded bg-sky-50 px-1 text-[10px] font-normal text-sky-700" title="a subcategory added to your list from Overture">from Overture</span>}
                          {n.node_kind === "category" && n.node_key === "old" &&
                            <span className="ml-1.5 text-[11px] font-normal text-slate-400" title="keywords of the old category list that have no subcategory in your list">old list</span>}
                          {n.path && <span className="block text-[11px] font-normal text-slate-500">{n.path}</span>}
                        </span>
                      </label>
                    </div>
                  </td>
                  <td className={td}><PrioritySelect n={n} wait={prioWait === n.node_key} onChoose={(c) => choosePriority(n, c)} /></td>
                  <td className={td}><Complete done={n.done} covered={n.covered} whole={n.pairs} /></td>
                  <td className={`${td} text-right tabular-nums text-slate-700`}>{fmt(n.todo)}</td>
                  <td className={`${td} text-right`}><BizCell o={n.overture_biz} g={n.google_biz} /></td>
                </tr>
              ))}
              {kwRows.length === 0 && <tr><td className={`${td} py-3 text-slate-600`} colSpan={5}>{kwFound ? "No keyword matches." : "No keywords."}</td></tr>}
            </tbody>
          </table>
        </div>

        {/* places */}
        <ListHead title="Places" ticked={nPl} busy={plBusy} onClear={() => setSel((s) => ({ ...s, states: [], locIds: [] }))}
          q={plQ} setQ={setPlQ} placeholder="Find a suburb or postcode"
          note={none.kw ? "counted for all keywords" : nKw === 1 && sel.ids.length === 1 ? `counted for “${kwNames[String(sel.ids[0])] ?? "1 keyword"}”` : `counted for the ${nKw} ticked keyword group(s)`} />
        <div className={`max-h-[430px] overflow-auto rounded-lg border border-slate-200 transition-opacity ${plBusy ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[800px] border-separate border-spacing-0 text-[13px]">
            <thead><tr>
              <th scope="col" className={th}>Place</th>
              <th scope="col" className={`${th} w-44`} title="done + covered by a nearby search (5 km)">Google searched</th>
              <th scope="col" className={`${th} w-32 text-right`}>To do</th>
              <th scope="col" className={`${th} w-40`} title="places whose Overture data is downloaded (all categories)">Overture places</th>
              <th scope="col" className={`${th} w-36 text-right`} title="businesses already in the database">Businesses found</th>
            </tr></thead>
            <tbody>
              {plRows.map((row) => {
                if ("more" in row) {
                  return (
                    <tr key={`more~${row.more}`}><td className={td} colSpan={5}>
                      <button className="min-h-8 text-sm text-blue-700 hover:underline disabled:opacity-50" style={{ marginLeft: row.depth * 22 + 30 }}
                        disabled={plWait.has(row.more)} onClick={() => morePl(row.more)}>
                        {plWait.has(row.more) ? "loading…" : `Show the next ${LOC_PAGE}`}</button>
                    </td></tr>
                  );
                }
                const { n, depth, inherited } = row;
                const label = placeLabel(n);
                const det = plKw[n.node_key];
                return (
                  <Fragment key={n.node_key}>
                  <tr className="hover:bg-slate-50">
                    <td className={td}>
                      <div className="flex items-center gap-1.5" style={{ paddingLeft: depth * 22 }}>
                        {n.has_children
                          ? <Caret open={plOpen.includes(n.node_key)} wait={plWait.has(n.node_key)} label={label} onClick={() => togglePl(n)} />
                          : n.level === "location"
                            ? <Caret open={!!det} wait={det === "loading"} label={`keywords of ${label}`} onClick={() => togglePlKw(n)} />
                            : <span className="w-6 flex-none" />}
                        <label className="flex min-h-8 cursor-pointer items-center gap-2">
                          <input type="checkbox" className="h-4 w-4 flex-none accent-blue-700" checked={inherited || plTicked(n)} disabled={inherited}
                            title={inherited ? "included by the tick above" : undefined} onChange={() => tickPl(n)} />
                          <span className={n.level === "country" ? "font-semibold" : ""}>{label}</span>
                        </label>
                      </div>
                    </td>
                    <td className={td}>
                      {n.level === "location" && n.keywords === 1
                        ? <Chip s={n.done ? "done" : n.covered ? "covered" : n.failed ? "failed" : n.blocked ? "blocked" : "to do"} />
                        : <Complete done={n.done} covered={n.covered} whole={n.pairs}
                            unit={n.level === "location" ? "keywords" : undefined} />}
                    </td>
                    <td className={`${td} text-right tabular-nums text-slate-700`}>{fmt(n.todo)}</td>
                    <td className={td}><OvCell n={n} /></td>
                    <td className={`${td} text-right`}><BizCell o={n.overture_biz} g={n.google_biz} /></td>
                  </tr>
                  {det && <PlaceKwRows det={det} indent={depth * 22 + 60} />}
                  </Fragment>
                );
              })}
              {plRows.length === 0 && <tr><td className={`${td} py-3 text-slate-600`} colSpan={5}>{plFound ? "No place matches." : "No places."}</td></tr>}
            </tbody>
          </table>
        </div>

        {/* footer line */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[13px] text-slate-700">
          <span>
            <b className="text-slate-900">{fmt(footer?.searches_to_do)}</b> searches to do · {fmt(footer?.collectors_collecting)} collectors collecting now · {scopeText}
          </span>
          <span className={`text-xs ${saveState === "error" ? "text-red-700" : "text-slate-500"}`}>
            {saveState === "saving" ? "saving…" : saveState === "error" ? "not saved" : "saved"}
          </span>
        </div>
      </section>

      <div className="flex flex-wrap items-stretch gap-4">
        <CollectRun placeCounts={placeCounts} release={release} sel={sel} kwNames={kwNames} />

        <section className="flex min-w-0 flex-[1_1_520px] flex-col gap-3 rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">Team apps · Google</h2>
              <p className="text-xs text-slate-600">Each desktop app has its own key and takes one search at a time</p>
            </div>
            <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700">{online.length} online · {collectors.length} app(s)</span>
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full min-w-[460px] border-separate border-spacing-0 text-[13px]">
              <thead><tr>
                <th scope="col" className={th}>App</th>
                <th scope="col" className={`${th} w-24`}>State</th>
                <th scope="col" className={th}>Now</th>
                <th scope="col" className={`${th} w-28`}>Last seen</th>
              </tr></thead>
              <tbody>
                {collectors.map((c) => (
                  <tr key={c.id}>
                    <td className={td}>{c.name}{c.app_version && <span className="text-slate-500"> · v{c.app_version}</span>}</td>
                    <td className={td}>{c.paused ? "paused" : c.state ?? "—"}</td>
                    <td className={`${td} text-slate-700`}>{c.status_text ?? "—"}</td>
                    <td className={`${td} text-slate-700`}>{ago(c.last_seen_at, now)}</td>
                  </tr>
                ))}
                {collectors.length === 0 && <tr><td className={`${td} py-3 text-slate-600`} colSpan={4}>No team app connected yet.</td></tr>}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-slate-600">
            An app takes the next search (most important keyword × place still to do), holds it for 10 minutes, and sends
            the results back. If the app stops, the search goes back to the queue.
          </p>
        </section>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ small parts
/** children lists that were loaded AFTER the ticks changed (not in `stale`) */
function freshOnly<T>(kids: Record<string, T>, stale: Set<string>): Record<string, T> {
  return Object.fromEntries(Object.entries(kids).filter(([k]) => !stale.has(k)));
}

function ListHead({ title, ticked, busy, onClear, q, setQ, placeholder, note }: {
  title: string; ticked: number; busy: boolean; onClear: () => void; q: string; setQ: (v: string) => void;
  placeholder: string; note: string;
}) {
  return (
    <div className="mb-2 mt-5 flex flex-wrap items-end justify-between gap-2">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h3 className="text-[15px] font-semibold">{title}</h3>
        <span className="text-xs text-slate-600">{note}</span>
        {ticked > 0 && <button onClick={onClear} className="text-xs text-blue-700 hover:underline">clear {ticked} tick(s)</button>}
        <span className={`text-xs text-slate-500 transition-opacity ${busy ? "opacity-100" : "opacity-0"}`} aria-live="polite">{busy ? "updating…" : ""}</span>
      </div>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        className="h-9 w-64 rounded-lg border border-slate-300 px-3 text-sm" />
    </div>
  );
}

function Caret({ open, wait, label, onClick }: { open: boolean; wait: boolean; label: string; onClick: () => void }) {
  return (
    <button onClick={onClick} aria-expanded={open} aria-label={`${open ? "Close" : "Open"} ${label}`} disabled={wait}
      className="flex h-6 w-6 flex-none items-center justify-center rounded text-slate-500 hover:bg-slate-100 hover:text-slate-900">
      {wait
        ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-slate-600" />
        : <svg viewBox="0 0 20 20" className={`h-3.5 w-3.5 transition-transform duration-150 ${open ? "rotate-90" : ""}`} aria-hidden="true">
            <path d="M7 4l6 6-6 6" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>}
    </button>
  );
}

/** Complete = done + covered, as one bar (dark = done, light = covered) and one number. */
function Complete({ done, covered, whole, unit }: { done: number; covered: number; whole: number; unit?: string }) {
  return (
    <div className="flex items-center gap-2" title={`${fmt(done)} searched here (${pct(done, whole)}) · ${fmt(covered)} covered by a nearby search (${pct(covered, whole)}) · of ${fmt(whole)}${unit ? " " + unit : ""}`}>
      <div className="flex h-1.5 w-24 overflow-hidden rounded-full bg-slate-200">
        <div className="bg-blue-700 transition-[width] duration-300" style={{ width: barW(done, whole) }} />
        <div className="bg-blue-300 transition-[width] duration-300" style={{ width: barW(covered, whole) }} />
      </div>
      <span className="tabular-nums text-slate-700">{unit ? `${fmt(done + covered)} of ${fmt(whole)} ${unit}` : pct(done + covered, whole)}</span>
    </div>
  );
}

/** opened place: one line per ticked keyword (what Google search did there) */
function PlaceKwRows({ det, indent }: { det: { rows: PlaceKw[]; total: number; all: boolean } | "loading" | { error: string }; indent: number }) {
  const cell = "border-b border-slate-100 bg-slate-50/70 px-3 py-1.5 text-[12px]";
  if (det === "loading") return <tr><td colSpan={5} className={cell}><span style={{ marginLeft: indent }} className="text-slate-500">loading…</span></td></tr>;
  if ("error" in det) return <tr><td colSpan={5} className={cell}><span style={{ marginLeft: indent }} className="text-red-700">{det.error}</span></td></tr>;
  if (!det.rows.length) {
    return <tr><td colSpan={5} className={cell}><span style={{ marginLeft: indent }} className="text-slate-500">
      {det.all ? "No keyword has been searched here yet (tick keywords to see each one)." : "No keyword ticked."}</span></td></tr>;
  }
  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : "");
  return (
    <>
      {det.rows.map((r) => {
        const s = r.google_status;
        return (
          <tr key={r.keyword_id}>
            <td className={cell}><span style={{ marginLeft: indent }} className="text-slate-700">{r.keyword}</span></td>
            <td className={cell} colSpan={2}>
              {s === "done" ? <><Chip s="done" /> <span className="ml-1 text-slate-600">searched {day(r.google_done_at)} · Google showed {fmt(r.listings ?? 0)} place(s)</span></>
                : s === "covered" ? <><Chip s="covered" /> <span className="ml-1 text-slate-600">no own search needed: the {r.covered_by_city ?? "nearby"} search{r.covered_km != null ? ` (${r.covered_km} km away)` : ""} covers it</span></>
                : s === "failed" ? <><Chip s="failed" /> <span className="ml-1 text-red-700">{r.google_error}</span></>
                : <><Chip s="to do" /> <span className="ml-1 text-slate-500">not searched here yet</span></>}
            </td>
            <td className={cell} colSpan={2}>
              <span className="float-right text-slate-600">{s === "done" || s === "covered" ? `${fmt(r.kw_google_rows ?? 0)} business(es) in this place` : ""}</span>
            </td>
          </tr>
        );
      })}
      {det.total > det.rows.length && (
        <tr><td colSpan={5} className={cell}><span style={{ marginLeft: indent }} className="text-slate-500">showing {det.rows.length} of {fmt(det.total)} ticked keywords</span></td></tr>
      )}
    </>
  );
}

const CHIP: Record<string, string> = {
  done: "bg-blue-100 text-blue-900", covered: "bg-sky-50 text-sky-900 ring-1 ring-sky-200", "to do": "bg-slate-100 text-slate-700",
  failed: "bg-red-100 text-red-800", blocked: "bg-amber-100 text-amber-900",
};
function Chip({ s }: { s: string }) {
  return <span className={`rounded px-1.5 py-0.5 text-xs ${CHIP[s] ?? "bg-slate-100"}`}>{s}</span>;
}

/** Overture is per place: how many places of this area have their Overture data (all categories). */
function OvCell({ n }: { n: PlaceNode }) {
  if (n.level === "location") {
    const s = n.overture_status ?? "not done";
    return s === "done" ? <span className="text-xs text-orange-800">done</span>
      : <span className="text-xs text-slate-500">{s === "not done" ? "not yet" : s}</span>;
  }
  if (!n.overture_done) return <span className="text-xs text-slate-500">not yet</span>;
  return (
    <div className="flex items-center gap-2" title={`${fmt(n.overture_done)} of ${fmt(n.locations)} places`}>
      <div className="flex h-1.5 w-16 overflow-hidden rounded-full bg-slate-200">
        <div className="bg-orange-600" style={{ width: barW(n.overture_done, n.locations) }} />
      </div>
      <span className="text-xs tabular-nums text-orange-800">{fmt(n.overture_done)} / {fmt(n.locations)}</span>
    </div>
  );
}

/** Businesses already found: from Overture (category match) and from Google searches of the keyword. */
function BizCell({ o = 0, g = 0 }: { o?: number; g?: number }) {
  if (!o && !g) return <span className="text-xs text-slate-400">0</span>;
  return (
    <div className="flex flex-col items-end leading-tight" title={`${fmt(o)} from Overture · ${fmt(g)} from Google`}>
      <span className="font-semibold tabular-nums text-slate-900">{fmt(o + g)}</span>
      <span className="whitespace-nowrap text-[11px] text-slate-600">
        {o ? <span className="text-orange-800">{fmt(o)} Overture</span> : null}{o && g ? " · " : ""}{g ? <span className="text-blue-800">{fmt(g)} Google</span> : null}
      </span>
    </div>
  );
}

const PRIO_LABEL: Record<PriorityChoice | "mixed", string> = { high: "High", normal: "Normal", low: "Low", paused: "Paused", mixed: "Mixed" };
function PrioritySelect({ n, wait, onChoose }: { n: KwNode; wait: boolean; onChoose: (c: PriorityChoice) => void }) {
  const v = priorityChoice(n);
  const tone = v === "high" ? "border-blue-300 bg-blue-50 text-blue-900" : v === "paused" ? "border-amber-300 bg-amber-50 text-amber-900"
    : v === "low" ? "text-slate-500" : "text-slate-800";
  return (
    <select value={v} disabled={wait} aria-label={`Priority of ${n.label}`}
      title={n.node_kind === "keyword" ? "High runs first. Paused is not collected." : "Sets every keyword in this group"}
      onChange={(e) => onChoose(e.target.value as PriorityChoice)}
      className={`h-8 w-28 rounded-md border border-slate-300 bg-white px-1.5 text-xs ${tone} ${wait ? "opacity-50" : ""}`}>
      {v === "mixed" && <option value="mixed" disabled>Mixed</option>}
      {(["high", "normal", "low", "paused"] as const).map((c) => <option key={c} value={c}>{PRIO_LABEL[c]}</option>)}
    </select>
  );
}

function placeLabel(n: PlaceNode): string {
  if (n.level === "country") return areaName(n.node_key);
  if (n.level === "state") { const [c, s] = n.node_key.split("|"); return areaName(c, s); }
  return n.label;
}

function ago(iso: string | null, now: number): string {
  if (!iso) return "never";
  if (!now) return "…";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 90) return `${s} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}
