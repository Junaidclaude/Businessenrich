"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";
import AuthCard, { buttonCls, inputCls } from "@/components/auth/AuthCard";

// Sign up with Supabase Auth (email + password, PUBLIC key only). A new account is a normal user (not an admin):
// admins are only the ones listed in the admins table.
export default function SignupPage() {
  const router = useRouter();
  const { env, problem } = readPublicEnv();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!env) return;
    setError(null);
    if (password.length < 8) { setError("Use at least 8 characters for the password."); return; }
    if (password !== password2) { setError("The two passwords are not the same."); return; }
    setBusy(true);
    const { data, error } = await createClient(env).auth.signUp({
      email: email.trim(), password,
      options: { emailRedirectTo: `${window.location.origin}/auth/callback?next=/home` },
    });
    setBusy(false);
    if (error) { setError(error.message); return; }
    if (data.session) {           // e-mail confirmation is off in Supabase: logged in straight away
      router.replace("/home");
      router.refresh();
      return;
    }
    setSent(true);                // confirmation on: the user clicks the link in the e-mail first
  }

  if (sent) {
    return (
      <AuthCard title="Check your email" subtitle={`We sent a confirmation link to ${email.trim()}.`}
                footer={<>Already confirmed? <Link href="/login" className="font-medium text-indigo-600 hover:underline">Log in</Link></>}>
        <p className="text-sm text-slate-600">Open the link in that email to activate your account. Nothing arrived? Check the spam folder.</p>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Create your account" subtitle="Free. Just an email and a password."
              footer={<>Already have an account? <Link href="/login" className="font-medium text-indigo-600 hover:underline">Log in</Link></>}>
      <form onSubmit={onSubmit} className="space-y-4">
        {problem && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{problem}</p>}
        <label className="block text-sm font-medium text-slate-700">Work email
          <input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className={inputCls} />
        </label>
        <label className="block text-sm font-medium text-slate-700">Password
          <input type="password" required minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} className={inputCls} />
          <span className="mt-1 block text-xs font-normal text-slate-400">at least 8 characters</span>
        </label>
        <label className="block text-sm font-medium text-slate-700">Repeat password
          <input type="password" required autoComplete="new-password" value={password2} onChange={(e) => setPassword2(e.target.value)} className={inputCls} />
        </label>
        {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        <button type="submit" disabled={busy || !env} className={buttonCls}>{busy ? "Please wait…" : "Create account"}</button>
      </form>
    </AuthCard>
  );
}
