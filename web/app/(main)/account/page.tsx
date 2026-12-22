"use client";

import { useState } from "react";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";

// My account: set a new password (also the landing page of the "Forgot password?" e-mail link).
export default function Account() {
  const { env } = readPublicEnv();
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!env) return;
    if (pw.length < 8) { setMsg({ ok: false, text: "Use at least 8 characters." }); return; }
    if (pw !== pw2) { setMsg({ ok: false, text: "The two passwords are not the same." }); return; }
    setBusy(true);
    const { error } = await createClient(env).auth.updateUser({ password: pw });
    setBusy(false);
    setMsg(error ? { ok: false, text: error.message } : { ok: true, text: "Password changed." });
    if (!error) { setPw(""); setPw2(""); }
  }

  const box = "mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
  return (
    <div className="max-w-md space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">My account</h1>
      <form onSubmit={save} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Set a new password</h2>
        <label className="block text-sm font-medium text-slate-700">New password
          <input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} className={box} />
        </label>
        <label className="block text-sm font-medium text-slate-700">Repeat new password
          <input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} className={box} />
        </label>
        {msg && <p className={`rounded-lg p-3 text-sm ${msg.ok ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700"}`}>{msg.text}</p>}
        <button disabled={busy || !env} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50">
          {busy ? "Saving…" : "Save password"}
        </button>
      </form>
    </div>
  );
}
