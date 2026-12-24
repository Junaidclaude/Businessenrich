"use client";

import { useMemo, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { previewProfile, saveProfile, type Preview } from "@/app/admin/keywords/actions";

/** YOUR category list: a Business Category (id C##, group "") or a subcategory (G/O####, group = its Business Category) */
export type Cat = { id: string; name: string; group: string };
const catLabel = (c: Cat) => c.group ? `${c.name} — ${c.group} · ${c.id}` : `ALL of ${c.name} (Business Category) · ${c.id}`;

const split = (s: string) => s.split(/[,\n]/).map((x) => x.trim().toLowerCase()).filter(Boolean);

/** Keyword profile: subcategories / whole Business Categories + name words + exclude words. Preview, then Save. */
export default function ProfileEditor({ keywordId, cats, initial }: {
  keywordId: number; cats: Cat[]; initial: { cats: string[]; words: string[]; excl: string[]; note: string };
}) {
  const router = useRouter();
  const byId = useMemo(() => new Map(cats.map((c) => [c.id, c])), [cats]);
  const byLabel = useMemo(() => new Map(cats.map((c) => [catLabel(c), c.id])), [cats]);
  const [sel, setSel] = useState<string[]>(initial.cats);
  const [find, setFind] = useState("");
  const [words, setWords] = useState(initial.words.join(", "));
  const [excl, setExcl] = useState(initial.excl.join(", "));
  const [note, setNote] = useState(initial.note);
  const [pv, setPv] = useState<Preview | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [busy, start] = useTransition();

  const changed = () => { setPv(null); setMsg(null); };
  const add = (label: string) => {
    setFind(label);
    const fid = byLabel.get(label);
    if (fid && !sel.includes(fid)) { setSel([...sel, fid]); setFind(""); changed(); }
  };
  const doPreview = () => start(async () => {
    const r = await previewProfile(sel, split(words), split(excl));
    if (r.error) setMsg({ kind: "error", text: r.error }); else { setPv(r.preview!); setMsg(null); }
  });
  const doSave = () => start(async () => {
    if (!confirm("Save this profile and tag the matching Overture rows?\n\nRows that no longer match are switched off (not deleted).")) return;
    const r = await saveProfile(keywordId, sel, split(words), split(excl), note);
    if (r.error) { setMsg({ kind: "error", text: r.error }); return; }
    const x = r.result ?? {};
    setMsg({ kind: "ok", text: `Saved. ${x.matches} Overture rows match: ${x.added} newly tagged, ${x.changed} changed, ` +
                               `${x.switched_off} switched off; ${x.locations_updated} location counts updated.` });
    router.refresh();
  });
  const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";

  return (
    <section className="space-y-3 rounded-lg bg-white p-4 shadow-sm">
      <h2 className="font-semibold">Profile</h2>

      <div>
        <div className="text-xs text-slate-500">Subcategories of your list (a Business Category = all its subcategories)</div>
        <div className="mt-1 flex flex-wrap gap-1.5">
          {sel.length === 0 && <span className="text-sm text-slate-400">no category</span>}
          {sel.map((fid) => (
            <span key={fid} className="flex items-center gap-1 rounded-full bg-indigo-50 px-2 py-0.5 text-sm text-indigo-900 ring-1 ring-indigo-200">
              {byId.get(fid)?.group === "" ? "ALL of " : ""}{byId.get(fid)?.name ?? fid} <span className="text-xs text-indigo-500">{fid}</span>
              {byId.get(fid)?.group ? <span className="text-xs text-indigo-400">· {byId.get(fid)?.group}</span> : null}
              <button type="button" onClick={() => { setSel(sel.filter((x) => x !== fid)); changed(); }}
                      className="ml-0.5 text-indigo-500 hover:text-red-600" aria-label="remove">×</button>
            </span>
          ))}
        </div>
        <input value={find} list="cat-list" onChange={(e) => add(e.target.value)} placeholder="add a subcategory or Business Category: type to search…"
               autoComplete="off" className={`${box} mt-2 block w-96`} />
        <datalist id="cat-list">
          {cats.map((c) => <option key={c.id} value={catLabel(c)} />)}
        </datalist>
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-xs text-slate-500">Name words (comma separated; match the START of a word: “psycholog” finds psychologist)
          <textarea value={words} onChange={(e) => { setWords(e.target.value); changed(); }} rows={2}
                    placeholder="e.g. psycholog, counsell, mental health" className={`${box} mt-1 block w-full`} />
        </label>
        <label className="text-xs text-slate-500">Exclude words (a name with one of these is never tagged)
          <textarea value={excl} onChange={(e) => { setExcl(e.target.value); changed(); }} rows={2}
                    placeholder="e.g. financial, massage" className={`${box} mt-1 block w-full`} />
        </label>
      </div>
      <label className="block text-xs text-slate-500">Note
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} className={`${box} mt-1 block w-full`} />
      </label>

      <div className="flex gap-2">
        <button onClick={doPreview} disabled={busy} className="rounded border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-50">
          {busy && !pv ? "Working…" : "1. Preview"}
        </button>
        <button onClick={doSave} disabled={busy || !pv} className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50">
          2. Save + tag Overture rows
        </button>
      </div>

      {msg && <div className={`rounded p-3 text-sm ${msg.kind === "error" ? "bg-red-50 text-red-700" : "bg-green-50 text-green-800"}`}>{msg.text}</div>}

      {pv && (
        <div className="rounded border border-slate-200 p-3 text-sm">
          <p>
            <b>{pv.total.toLocaleString()}</b> Overture rows match ({pv.categories} subcategories after expanding):
            {" "}{pv.by_category.toLocaleString()} by category, {pv.by_name.toLocaleString()} by name word.
          </p>
          <ul className="mt-2 grid gap-x-4 text-slate-700 md:grid-cols-2">
            {pv.sample.map((s, i) => (
              <li key={i}>• {s.name} <span className="text-xs text-slate-500">{[s.suburb, s.state].filter(Boolean).join(", ")} · {s.via === "overture_name" ? "name" : "category"}</span></li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
