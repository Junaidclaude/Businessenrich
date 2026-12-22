import Link from "next/link";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { checkAdmin } from "@/lib/admin";

export const dynamic = "force-dynamic";

// Every /admin page goes through here: logged in AND in the admins table, otherwise a friendly message.
export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  const { env, problem } = readPublicEnv();
  if (!env) return <main className="mx-auto max-w-2xl p-8"><p className="rounded bg-amber-50 p-4">{problem}</p></main>;
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) redirect("/login");
  const email = (data.claims as { email?: string }).email ?? "";

  const check = await checkAdmin(supabase);
  if (check.error) {
    return (
      <main className="mx-auto max-w-xl p-10 text-center">
        <h1 className="mb-3 text-xl font-semibold">Could not check admin access</h1>
        <p className="text-slate-600">The check itself failed (this does not mean you are not an admin):</p>
        <p className="mt-2 rounded bg-red-50 p-2 font-mono text-sm text-red-800">{check.error}</p>
        <p className="mt-3 text-sm text-slate-600">Reload the page. If it keeps happening, sign out and sign in again.</p>
        <Link href="/admin/locations" className="mt-5 inline-block rounded border border-slate-300 px-3 py-1.5 text-sm">Reload</Link>
      </main>
    );
  }
  if (!check.admin) {
    return (
      <main className="mx-auto max-w-xl p-10 text-center">
        <h1 className="mb-3 text-xl font-semibold">No access</h1>
        <p className="text-slate-600">
          Sorry, the admin pages are only for admins. You are logged in as <b>{email || "this user"}</b>, but this
          login is not in the admins list. Ask the owner to add you.
        </p>
        <Link href="/" className="mt-5 inline-block rounded border border-slate-300 px-3 py-1.5 text-sm">Back to businesses</Link>
      </main>
    );
  }

  return (
    <div className="mx-auto max-w-[1500px] p-4">
      <nav className="mb-4 flex flex-wrap items-center gap-4 border-b border-slate-200 pb-3 text-sm">
        <span className="font-semibold">Admin</span>
        <Link href="/admin/locations" className="text-blue-700 hover:underline">Locations</Link>
        <Link href="/admin/jobs" className="text-blue-700 hover:underline">Jobs</Link>
        <Link href="/" className="text-slate-500 hover:underline">Businesses</Link>
        <span className="ml-auto text-slate-500">{email}</span>
      </nav>
      {children}
    </div>
  );
}
