"use client";

import { useEffect, useRef, useState } from "react";
import PatternBuilder from "@/components/admin/PatternBuilder";
import { MAX_PATTERNS, PATTERN_KEYS, cleanPattern, makeLocal, nameParts, patternOf } from "@/lib/emailFinder";

// Find email form: which combinations (patterns) the search asks about. The 13 usual ones can be ticked off, your own
// can be added ("f.l.last", or an example such as "s.p.porter" for the name typed above). Kept in this browser
// (localStorage) for the next searches; sent to findEmail as one hidden field (combos).

const STORE = "businessenrich.find.combos.v1";
type Saved = { off: string[]; custom: string[] };

export default function FindCombos() {
  const box = useRef<HTMLDivElement>(null);
  const [off, setOff] = useState<string[]>([]);
  const [custom, setCustom] = useState<string[]>([]);
  const [name, setName] = useState<[string, string]>(["", ""]);
  const [text, setText] = useState("");
  const [err, setErr] = useState("");
  const [loaded, setLoaded] = useState(false);

  // the saved choice of this browser
  useEffect(() => {
    try {
      const s = JSON.parse(localStorage.getItem(STORE) ?? "null") as Saved | null;
      if (s) {
        setOff((s.off ?? []).filter((k) => PATTERN_KEYS.includes(k)));
        setCustom((s.custom ?? []).map(cleanPattern).filter((k) => k && !PATTERN_KEYS.includes(k)));
      }
    } catch { /* nothing saved */ }
    setLoaded(true);
  }, []);
  useEffect(() => {
    if (loaded) localStorage.setItem(STORE, JSON.stringify({ off, custom }));
  }, [off, custom, loaded]);

  // the name typed in the form, for the examples
  useEffect(() => {
    const form = box.current?.closest("form");
    if (!form) return;
    const value = (n: string) => String((form.elements.namedItem(n) as HTMLInputElement | null)?.value ?? "");
    // only the name fields: a state change while typing in this panel's own box would reset that box
    const read = (e?: Event) => {
      const t = e?.target as HTMLInputElement | null;
      if (!t || t.name === "first" || t.name === "last") setName([value("first"), value("last")]);
    };
    read();
    form.addEventListener("input", read);
    return () => form.removeEventListener("input", read);
  }, []);

  const typed = nameParts(name[0]).join("");
  const f = typed || "jane";
  const l = nameParts(name[1]).join("") || (typed ? "" : "smith");
  const example = (k: string) => makeLocal(k, f, l) || "needs a last name";

  const selected = [...PATTERN_KEYS.filter((k) => !off.includes(k)), ...custom];
  const full = selected.length >= MAX_PATTERNS;

  const add = (picked?: string) => {
    const raw = text.trim().toLowerCase().split("@")[0];
    if (!picked && !raw) return;
    const key = picked || cleanPattern(raw) || patternOf(raw, f, l || "smith");
    if (!key) {
      setErr(`Could not read "${raw}" for ${f} ${l || "smith"}: choose the parts above instead.`);
      return;
    }
    if (PATTERN_KEYS.includes(key)) setOff(off.filter((k) => k !== key));
    else if (custom.includes(key)) { setErr(`${key} is already in the list.`); return; }
    else if (full) { setErr(`At most ${MAX_PATTERNS} combinations in one search.`); return; }
    else setCustom([...custom, key]);
    setText("");
    setErr("");
  };

  const row = "flex items-center gap-2 text-xs";
  return (
    <div ref={box}>
      <input type="hidden" name="combos" value={selected.join(",")} />
      <details className="rounded-lg border border-slate-200">
        <summary className="flex cursor-pointer items-center justify-between px-3 py-2 text-xs font-semibold text-slate-600">
          <span>Combinations</span>
          <span className="font-normal text-slate-500">{selected.length} address{selected.length === 1 ? "" : "es"} · edit</span>
        </summary>
        <div className="space-y-2 border-t border-slate-200 px-3 py-2">
          <div className="space-y-0.5">
            {PATTERN_KEYS.map((k) => (
              <label key={k} className={row}>
                <input type="checkbox" checked={!off.includes(k)} disabled={full && off.includes(k)}
                       onChange={(e) => setOff(e.target.checked ? off.filter((x) => x !== k) : [...off, k])} />
                <span className="w-20 text-slate-700">{k}</span>
                <span className="truncate font-mono text-slate-400">{example(k)}</span>
              </label>
            ))}
            {custom.map((k) => (
              <div key={k} className={row}>
                <button type="button" title="remove" onClick={() => setCustom(custom.filter((x) => x !== k))}
                        className="w-[13px] text-center leading-none text-slate-400 hover:text-rose-600">×</button>
                <span className="w-20 text-indigo-700">{k}</span>
                <span className="truncate font-mono text-slate-400">{example(k)}</span>
              </div>
            ))}
          </div>
          <div className="rounded-md bg-slate-50 p-2">
            <PatternBuilder first={f} last={l || "smith"} action="Add" onPick={(k) => add(k)} />
          </div>
          <div className="flex gap-1">
            <input value={text} onChange={(e) => { setText(e.target.value); setErr(""); }} autoComplete="off"
                   onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }}
                   placeholder={`or type an address for ${f} ${l || "smith"}: ${makeLocal("f.l.last", f, l || "smith")}`}
                   className="w-full rounded-md border border-slate-200 px-2 py-1 text-xs placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none" />
            <button type="button" onClick={() => add()} disabled={!text.trim()}
                    className="rounded-md border border-slate-200 px-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              Add
            </button>
          </div>
          {err && <p className="text-[11px] text-rose-600">{err}</p>}
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span />
            {(off.length > 0 || custom.length > 0) && (
              <button type="button" onClick={() => { setOff([]); setCustom([]); setErr(""); }} className="underline hover:text-slate-700">
                Reset
              </button>
            )}
          </div>
        </div>
      </details>
    </div>
  );
}
