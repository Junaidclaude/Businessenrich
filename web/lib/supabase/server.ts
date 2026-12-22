import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";
import type { PublicEnv } from "@/lib/env";

// Supabase client for server components and server actions. It acts as the LOGGED-IN USER
// (session from the login cookies), so Row Level Security decides what it may read.
export async function createClient(env: PublicEnv) {
  const cookieStore = await cookies();
  return createServerClient(env.url, env.key, {
    cookies: {
      getAll() {
        return cookieStore.getAll();
      },
      setAll(cookiesToSet) {
        try {
          cookiesToSet.forEach(({ name, value, options }) => cookieStore.set(name, value, options));
        } catch {
          // Called from a server component (cookies are read-only there); proxy.ts refreshes the session.
        }
      },
    },
  });
}
