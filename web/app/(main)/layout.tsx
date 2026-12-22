import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import AppShell from "@/components/shell/AppShell";

export const dynamic = "force-dynamic";

// User pages (Companies, later People / Dashboard): logged in, inside the sidebar frame.
export default async function MainLayout({ children }: { children: React.ReactNode }) {
  const { env, problem } = readPublicEnv();
  if (!env) {
    return (
      <main className="mx-auto max-w-2xl p-8">
        <h1 className="mb-3 text-xl font-semibold">Setup needed</h1>
        <p className="rounded bg-amber-50 p-4 text-amber-900">{problem ?? "Configuration problem."}</p>
      </main>
    );
  }
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) redirect("/login");
  const email = (data.claims as { email?: string }).email ?? "";
  const admin = await isAdmin(supabase);
  return <AppShell email={email} admin={admin}>{children}</AppShell>;
}
