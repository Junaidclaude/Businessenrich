import { createBrowserClient } from "@supabase/ssr";
import type { PublicEnv } from "@/lib/env";

// Supabase client in the browser (used only by the login page), with the PUBLIC key.
export function createClient(env: PublicEnv) {
  return createBrowserClient(env.url, env.key);
}
