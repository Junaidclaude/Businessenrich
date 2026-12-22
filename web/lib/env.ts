// Public Supabase settings from web/.env.local. Only the PUBLIC anon / publishable key is allowed here:
// everything named NEXT_PUBLIC_ ends up in the browser. A secret / service_role key is refused.

export type PublicEnv = { url: string; key: string };

function isServiceRoleJwt(key: string): boolean {
  const parts = key.split(".");
  if (parts.length !== 3) return false;
  try {
    const json = atob(parts[1].replace(/-/g, "+").replace(/_/g, "/"));
    return JSON.parse(json)?.role === "service_role";
  } catch {
    return false;
  }
}

/** Returns the settings, or a message explaining what is wrong (the key itself is never included). */
export function readPublicEnv(): { env: PublicEnv | null; problem: string | null } {
  // Written out literally so Next.js can put the values into the browser bundle.
  const url = (process.env.NEXT_PUBLIC_SUPABASE_URL ?? "").trim();
  const key = (process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "").trim();
  if (!url || !key) {
    return {
      env: null,
      problem:
        "web/.env.local is missing or incomplete: copy web/.env.local.example to web/.env.local and fill in " +
        "NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY, then restart `npm run dev`.",
    };
  }
  if (key.startsWith("sb_secret_") || isServiceRoleJwt(key)) {
    return {
      env: null,
      problem:
        "Refusing to start: NEXT_PUBLIC_SUPABASE_ANON_KEY in web/.env.local is a SECRET / service_role key. " +
        "Replace it with the public anon or publishable (sb_publishable_...) key, and rotate the secret key " +
        "in the Supabase dashboard if it was ever exposed.",
    };
  }
  if (!/^https:\/\//.test(url)) {
    return { env: null, problem: "NEXT_PUBLIC_SUPABASE_URL in web/.env.local must start with https://" };
  }
  return { env: { url, key }, problem: null };
}
