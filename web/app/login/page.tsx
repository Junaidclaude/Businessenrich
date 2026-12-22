"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";

export default function LoginPage() {
  const router = useRouter();
  const { env, problem } = readPublicEnv();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!env) return;
    setBusy(true);
    setError(null);
    const { error } = await createClient(env).auth.signInWithPassword({ email: email.trim(), password });
    setBusy(false);
    if (error) {
      setError(error.message);
      return;
    }
    router.replace("/");
    router.refresh();
  }

  return (
    <main className="flex min-h-full items-center justify-center p-6">
      <form onSubmit={onSubmit} className="w-full max-w-sm space-y-4 rounded-xl bg-white p-6 shadow">
        <h1 className="text-xl font-semibold">Business viewer</h1>
        <p className="text-sm text-slate-500">Log in with the email and password of a Supabase Auth user.</p>
        {problem && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{problem}</p>}
        <label className="block text-sm">
          Email
          <input type="email" required autoComplete="username" value={email}
                 onChange={(e) => setEmail(e.target.value)}
                 className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
        </label>
        <label className="block text-sm">
          Password
          <input type="password" required autoComplete="current-password" value={password}
                 onChange={(e) => setPassword(e.target.value)}
                 className="mt-1 w-full rounded border border-slate-300 px-3 py-2" />
        </label>
        {error && <p className="rounded bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        <button type="submit" disabled={busy || !env}
                className="w-full rounded bg-slate-900 py-2 text-white disabled:opacity-50">
          {busy ? "Logging in…" : "Log in"}
        </button>
      </form>
    </main>
  );
}
