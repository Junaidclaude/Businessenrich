"use client";

import { useEffect, useRef, useState } from "react";
import PatternBuilder from "@/components/admin/PatternBuilder";
import { EXAMPLE_EXTRA, MAX_PATTERNS, PATTERN_KEYS, type SavedFormat, cleanPattern, describePattern, makeLocal, nameParts, patternOf } from "@/lib/emailFinder";

// Find email form: which combinations (patterns) the search asks about. The 13 usual ones can be ticked off, your own
// can be added: typed (f2_le2, or an address written for the example name), or with the helper (PatternBuilder: choose
// the parts or a known rule; closed until opened). Kept in this browser (localStorage) for the next searches, or, with
// `initial`, started from the saved list and kept by its form (People finder > Find email > Settings); sent as one
// hidden field (combos).

const STORE = "businessenrich.find.combos.v1";
type Saved = { off: string[]; custom: string[] };

export default function FindCombos({ saved = [], initial }: { saved?: SavedFormat[]; initial?: string[] }) {
  const box = useRef<HTMLDivElement>(null);
  const [off, setOff] = useState<string[]>([]);
  const [custom, setCustom] = useState<string[]>([]);
  const [name, setName] = useState<[string, string]>(["", ""]);
  const [err, setErr] = useState("");
  const [text, setText] = useState("");
  const [helper, setHelper] = useState(false);
  const [loaded, setLoaded] = useState(false);

  // the saved choice: the list given (Settings), else this browser's
  useEffect(() => {
    if (initial) {
      const keys = initial.length ? initial : PATTERN_KEYS;
      setOff(PATTERN_KEYS.filter((k) => !keys.includes(k)));
      setCustom(keys.filter((k) => !PATTERN_KEYS.includes(k)));
      setLoaded(true);
      return;
    }
    try {
      const s = JSON.parse(localStorage.getItem(STORE) ?? "null") as Saved | null;
      if (s) {
        setOff((s.off ?? []).filter((k) => PATTERN_KEYS.includes(k)));
        setCustom((s.custom ?? []).map(cleanPattern).filter((k) => k && !PATTERN_KEYS.includes(k)));
      }
    } catch { /* nothing saved */ }
    setLoaded(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial?.join(",")]);
  useEffect(() => {
    if (loaded && !initial) localStorage.setItem(STORE, JSON.stringify({ off, custom }));
  }, [off, custom, loaded, initial]);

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
  const example = (k: string) => makeLocal(k, f, l, EXAMPLE_EXTRA) || "needs a last name";

  const selected = [...PATTERN_KEYS.filter((k) => !off.includes(k)), ...custom];
  const full = selected.length >= MAX_PATTERNS;

  const add = (key: string) => {
    if (PATTERN_KEYS.includes(key)) setOff(off.filter((k) => k !== key));
    else if (custom.includes(key)) { setErr(`${key} is already in the list.`); return; }
    else if (full) { setErr(`At most ${MAX_PATTERNS} combinations in one search.`); return; }
    else setCustom([...custom, key]);
    setErr("");
    setText("");
  };
  // what is typed: a format (f2_le2) or an address written for the example name (ja_th)
  const raw = text.trim().toLowerCase().split("@")[0];
  const typedKey = raw ? cleanPattern(raw) || patternOf(raw, f, l || "smith") : "";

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
                <span className="w-20 truncate font-mono text-indigo-700" title={describePattern(k)}>{k}</span>
                <span className="truncate font-mono text-slate-400">{example(k)}</span>
              </div>
            ))}
          </div>
          <div className="flex gap-1">
            <input value={text} onChange={(e) => { setText(e.target.value); setErr(""); }} autoComplete="off" spellCheck={false}
                   onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (typedKey) add(typedKey); } }}
                   placeholder="type a format: f2_le2, first.l3" aria-label="type a format"
                   className="w-full rounded-md border border-slate-200 px-2 py-1 font-mono text-xs placeholder:font-sans placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none" />
            <button type="button" onClick={() => typedKey && add(typedKey)} disabled={!typedKey}
                    className="rounded-md bg-slate-800 px-2.5 text-xs font-semibold text-white hover:bg-slate-900 disabled:opacity-40">Add</button>
          </div>
          {raw && (
            <p className="text-[11px]">
              {typedKey ? <><span className="font-mono text-slate-800">{example(typedKey)}@</span> <span className="text-slate-500">{describePattern(typedKey)}</span></>
                        : <span className="text-rose-600">{"Not a format. Parts: first, middle, last, f2 (first 2 letters), fe2 (last 2 letters), f[2-3] (letters 2 to 3), m, l3, {yy} {yyyy} {mm} {dd} (birth date), {au} (text) … and . _ -"}</span>}
            </p>
          )}
          <button type="button" onClick={() => setHelper(!helper)} className="text-[11px] text-indigo-700 hover:underline">
            {helper ? "Close the helper" : "Help me make one: choose parts or a known rule"}
          </button>
          {helper && (
            <div className="rounded-md bg-slate-50 p-2">
              <PatternBuilder first={f} last={l || "smith"} action="Add" saved={saved} exclude={selected} onPick={add} />
            </div>
          )}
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
