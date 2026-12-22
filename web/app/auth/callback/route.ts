import { NextResponse } from "next/server";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

// The link in the sign-up / password e-mail lands here with ?code=...: it becomes a login session (cookie),
// then the user goes on to ?next (only a path inside this site is accepted).
export async function GET(request: Request) {
  const url = new URL(request.url);
  // the address the browser used (127.0.0.1 vs localhost matter: the login cookie belongs to one of them)
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host") ?? url.host;
  const proto = request.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "");
  const origin = /^[a-z0-9.:-]+$/i.test(host) ? `${proto}://${host}` : url.origin;
  const code = url.searchParams.get("code");
  const nextRaw = url.searchParams.get("next") ?? "/home";
  const next = /^\/[a-z0-9/_-]*$/i.test(nextRaw) && !nextRaw.startsWith("//") ? nextRaw : "/home";
  const { env } = readPublicEnv();
  if (env && code) {
    const supabase = await createClient(env);
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (!error) return NextResponse.redirect(new URL(next, origin));
  }
  const back = new URL("/login?confirm=failed", origin);
  return NextResponse.redirect(back);
}
