"use client";

import { useMemo, useState } from "react";
import SubmitButton from "@/components/admin/SubmitButton";

type Row = { e: string; c: string; w: string };
const MAX = 5000;
const EMAIL = /^[^\s@,;<>()"']{1,64}@[^\s@,;<>()"']+\.[^\s@,;<>()"']{2,}$/;

/** RFC-4180-ish CSV: quotes, "" inside quotes, new lines inside quotes; , ; or tab (the most common in line 1) */
function parseCsv(text: string): string[][] {
  const first = text.split(/\r?\n/, 1)[0] ?? "";
  const delim = [",", ";", "\t"].map((d) => [d, first.split(d).length] as const).sort((a, b) => b[1] - a[1])[0][0];
  const rows: string[][] = [];
  let row: string[] = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) {
      if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') q = false;
      else cell += ch;
    } else if (ch === '"') q = true;
    else if (ch === delim) { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cell); rows.push(row); row = []; cell = "";
    } else cell += ch;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.filter((r) => r.some((c) => c.trim()));
}

const clean = (s: string) => s.trim().replace(/^mailto:/i, "").replace(/^[<("']+|[>)"'.,;]+$/g, "");

/** file rows -> [{e, c, w}]: finds the email / company / website columns by their header (or the @ signs) */
function fromTable(table: string[][]): { rows: Row[]; note: string } {
  if (!table.length) return { rows: [], note: "" };
  const head = table[0].map((h) => h.trim().toLowerCase());
  const hasHeader = !head.some((h) => h.includes("@"));
  const body = hasHeader ? table.slice(1) : table;
  const find = (words: string[]) => (hasHeader ? head.findIndex((h) => words.some((w) => h.includes(w))) : -1);
  let ei = find(["email", "e-mail", "mail"]);
  if (ei < 0) {                                       // the column with the most @
    const cols = Math.max(...body.slice(0, 200).map((r) => r.length));
    let best = -1, bestN = 0;
    for (let c = 0; c < cols; c++) {
      const k = body.slice(0, 200).filter((r) => EMAIL.test(clean(r[c] ?? ""))).length;
      if (k > bestN) { best = c; bestN = k; }
    }
    ei = best;
  }
  if (ei < 0) return { rows: [], note: "no email column found" };
  const ci = find(["company", "business", "organisation", "organization", "name"]);
  const wi = find(["website", "domain", "url", "site", "web"]);
  const rows = body.map((r) => ({ e: clean(r[ei] ?? ""), c: ci >= 0 && ci !== ei ? (r[ci] ?? "").trim() : "", w: wi >= 0 && wi !== ei ? (r[wi] ?? "").trim() : "" }));
  const names = hasHeader ? [`email = “${table[0][ei]}”`, ci >= 0 && ci !== ei ? `company = “${table[0][ci]}”` : "", wi >= 0 && wi !== ei ? `website = “${table[0][wi]}”` : ""].filter(Boolean) : ["no header row: column with emails used"];
  return { rows, note: names.join(", ") };
}

/** pasted text -> rows: one email per line, optionally ", company, website"; several emails on one line also work */
function fromPaste(text: string): Row[] {
  const out: Row[] = [];
  for (const line of text.split(/\r?\n/)) {
    const parts = line.split(/[,;\t]/).map((p) => p.trim()).filter(Boolean);
    const emails = parts.map(clean).filter((p) => EMAIL.test(p));
    if (emails.length > 1) { for (const e of emails) out.push({ e, c: "", w: "" }); continue; }
    if (emails.length === 1) {
      const rest = parts.filter((p) => clean(p) !== emails[0]);
      const w = rest.find((p) => /^(https?:\/\/)?[\w-]+(\.[\w-]+)+(\/\S*)?$/i.test(p) && !p.includes(" ")) ?? "";
      const c = rest.find((p) => p !== w) ?? "";
      out.push({ e: emails[0], c, w });
    }
  }
  return out;
}

export default function BulkVerifyForm({ action }: { action: (fd: FormData) => Promise<void> }) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<{ name: string; rows: Row[]; note: string } | null>(null);
  const [fileErr, setFileErr] = useState("");

  const { rows, skipped, dupes } = useMemo(() => {
    const all = [...(file?.rows ?? []), ...fromPaste(text)];
    const seen = new Set<string>(), keep: Row[] = [];
    let bad = 0, dup = 0;
    for (const r of all) {
      if (!EMAIL.test(r.e)) { bad++; continue; }
      const k = r.e.toLowerCase();
      if (seen.has(k)) { dup++; continue; }
      seen.add(k); keep.push(r);
    }
    return { rows: keep, skipped: bad, dupes: dup };
  }, [text, file]);

  async function onFile(f: File | undefined) {
    setFileErr(""); setFile(null);
    if (!f) return;
    if (f.size > 5 * 1024 * 1024) { setFileErr("That file is over 5 MB. Split it into smaller lists."); return; }
    const txt = (await f.text()).replace(/^\uFEFF/, "");
    const res = fromTable(parseCsv(txt));
    if (!res.rows.length) { setFileErr(`No emails found in ${f.name}${res.note ? ` (${res.note})` : ""}.`); return; }
    setFile({ name: f.name, rows: res.rows, note: res.note });
  }

  const tooMany = rows.length > MAX;
  return (
    <form action={action} className="space-y-3">
      <input type="hidden" name="rows" value={tooMany ? "[]" : JSON.stringify(rows)} />
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={6} spellCheck={false}
                placeholder={"Paste emails, one per line. Optional: company and website after a comma\ninfo@smithplumbing.com.au\njane@gmail.com, Jane's Bakery, janesbakery.com.au"}
                className="w-full resize-y rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-[13px] text-slate-800 shadow-sm placeholder:font-sans placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100" />
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-1.5 text-sm text-slate-700 hover:border-indigo-300 hover:bg-indigo-50/50">
          <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth={2} aria-hidden="true"><path d="M12 16V4m0 0l-4 4m4-4l4 4M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3" strokeLinecap="round" strokeLinejoin="round" /></svg>
          {file ? "Change file" : "Upload CSV"}
          <input type="file" accept=".csv,.txt,text/csv,text/plain" className="sr-only" onChange={(e) => onFile(e.target.files?.[0])} />
        </label>
        {file && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 px-2.5 py-1 text-xs text-indigo-700">
            {file.name}: {file.rows.length.toLocaleString()} rows · {file.note}
            <button type="button" onClick={() => setFile(null)} className="font-bold hover:text-indigo-900" aria-label="Remove file">✕</button>
          </span>
        )}
        {fileErr && <span className="text-xs text-red-600">{fileErr}</span>}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <input name="name" maxLength={80} placeholder="List name (optional)"
               className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm shadow-sm placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100" />
        <SubmitButton disabled={!rows.length || tooMany} pendingText="Starting…"
                      className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-40">
          Verify {rows.length ? rows.length.toLocaleString() : ""} email{rows.length === 1 ? "" : "s"}
        </SubmitButton>
      </div>
      <p className={`text-xs ${tooMany ? "font-semibold text-red-600" : "text-slate-500"}`}>
        {tooMany ? `${rows.length.toLocaleString()} emails: at most ${MAX.toLocaleString()} per list. Split it.`
          : rows.length ? `${rows.length.toLocaleString()} email${rows.length === 1 ? "" : "s"} ready` : `Up to ${MAX.toLocaleString()} emails per list (CSV from Excel, Hunter, Apollo… the email column is found by itself)`}
        {skipped > 0 && ` · ${skipped.toLocaleString()} not valid emails skipped`}
        {dupes > 0 && ` · ${dupes.toLocaleString()} duplicates removed`}
      </p>
    </form>
  );
}
