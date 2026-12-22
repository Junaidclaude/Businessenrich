"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";
import AuthCard, { buttonCls, inputCls } from "@/components/auth/AuthCard";

export default function LoginPage() {
  const router = useRouter();
  const { env, problem } = readPublicEnv();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!env) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    const { error } = await createClient(env).auth.signInWithPassword({ email: email.trim(), password });
    setBusy(false);
    if (error) {
      setError(error.message === "Email not confirmed"
        ? "Your email is not confirmed yet: open the link in the email we sent you, then log in."
        : error.message);
      return;
    }
    router.replace("/home");
    router.refresh();
  }

  async function forgot() {
    if (!env) return;
    if (!email.trim()) { setError("Type your email first, then click “Forgot password?”."); return; }
    setBusy(true);
    setError(null);
    const { error } = await createClient(env).auth.resetPasswordForEmail(email.trim(), {
      redirectTo: `${window.location.origin}/auth/callback?next=/account`,
    });
    setBusy(false);
    if (error) setError(error.message);
    else setInfo("If this email has an account, a link to set a new password is on its way.");
  }

  return (
    <AuthCard title="Welcome back" subtitle="Log in to your account."
              footer={<>New here? <Link href="/signup" className="font-medium text-indigo-600 hover:underline">Create an account</Link></>}>
      <form onSubmit={onSubmit} className="space-y-4">
        {problem && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{problem}</p>}
        <label className="block text-sm font-medium text-slate-700">Email
          <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls} />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          <span className="flex justify-between">Password
            <button type="button" onClick={forgot} className="text-xs font-normal text-indigo-600 hover:underline">Forgot password?</button>
          </span>
          <input type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputCls} />
        </label>
        {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        {info && <p className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{info}</p>}
        <button type="submit" disabled={busy || !env} className={buttonCls}>{busy ? "Please wait…" : "Log in"}</button>
      </form>
    </AuthCard>
  );
}
