import Link from "next/link";
import { redirect } from "next/navigation";

export const dynamic = "force-dynamic";

// Public landing page (logged-out visitors). Logged-in visitors are sent to /home by proxy.ts.
// Old viewer links with ?id= open that company's profile (the login comes first if needed).
// (Earlier versions of this file: _archive/backups_2026-12-22/app_page.backup_*.tsx.)
const FEATURES = [
  { title: "Every local business", text: "Google Maps listings and Overture places in one list, duplicates merged, nothing thrown away." },
  { title: "The people behind them", text: "Owners, directors and managers, with the exact page of their own website that names them." },
  { title: "Real contacts only", text: "Phones, emails and social links as published. We never guess an email address." },
  { title: "Search by keyword", text: "“mental health”, “dentist”, “plumber”: see who offers it, suburb by suburb." },
  { title: "Filters that matter", text: "Category, state, suburb, rating, has email / phone / website / people / social." },
  { title: "Export in one click", text: "Download any filtered list of companies or people as a CSV for your CRM." },
];

export default async function Landing({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  if (typeof sp.id === "string" && /^\d+$/.test(sp.id)) redirect(`/companies/${sp.id}`);

  return (
    <div className="min-h-screen bg-[#0b1430] text-white">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <Link href="/" className="flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-400 to-violet-600 text-sm font-bold">B</span>
          <span className="font-semibold">BusinessEnrich</span>
        </Link>
        <nav className="flex items-center gap-2 text-sm">
          <Link href="/login" className="rounded-lg px-4 py-2 text-slate-200 hover:bg-white/10">Log in</Link>
          <Link href="/signup" className="rounded-lg bg-indigo-500 px-4 py-2 font-medium shadow-lg hover:bg-indigo-400">Sign up free</Link>
        </nav>
      </header>

      <section className="relative mx-auto max-w-6xl px-6 pb-20 pt-14 text-center">
        <div className="pointer-events-none absolute left-1/2 top-0 h-72 w-[40rem] -translate-x-1/2 rounded-full bg-indigo-500/25 blur-3xl" aria-hidden="true" />
        <p className="relative mx-auto w-fit rounded-full bg-white/10 px-3 py-1 text-xs text-indigo-200 ring-1 ring-white/15">
          Local business data for Australia and New Zealand
        </p>
        <h1 className="relative mx-auto mt-5 max-w-3xl text-4xl font-semibold tracking-tight sm:text-5xl">
          Find local businesses and the people who run them
        </h1>
        <p className="relative mx-auto mt-4 max-w-2xl text-lg text-slate-300">
          One searchable database of companies, contacts and decision makers, built from public listings and each
          business’s own website.
        </p>
        <div className="relative mt-8 flex flex-wrap justify-center gap-3">
          <Link href="/signup" className="rounded-xl bg-indigo-500 px-6 py-3 font-semibold shadow-lg hover:bg-indigo-400">Create a free account</Link>
          <Link href="/login" className="rounded-xl bg-white/10 px-6 py-3 font-semibold ring-1 ring-white/20 hover:bg-white/15">Log in</Link>
        </div>

        {/* product preview (illustration with made-up names, not real data) */}
        <div className="relative mx-auto mt-14 max-w-4xl overflow-hidden rounded-2xl bg-white text-left text-slate-800 shadow-2xl ring-1 ring-white/10">
          <div className="flex items-center gap-1.5 border-b border-slate-100 bg-slate-50 px-4 py-2.5">
            <span className="h-2.5 w-2.5 rounded-full bg-slate-300" /><span className="h-2.5 w-2.5 rounded-full bg-slate-300" /><span className="h-2.5 w-2.5 rounded-full bg-slate-300" />
            <span className="ml-3 text-xs text-slate-400">Companies · keyword: example</span>
          </div>
          <table className="w-full text-sm">
            <thead className="text-left text-[11px] uppercase tracking-wide text-slate-400">
              <tr><th className="px-4 py-2">Company</th><th className="px-4 py-2">Location</th><th className="px-4 py-2">Contacts</th><th className="px-4 py-2">People</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {[["Example Clinic", "Suburb A, ACT", "phone · email · website", "3"],
                ["Sample Practice", "Suburb B, NSW", "phone · website", "1"],
                ["Demo Services", "Suburb C, VIC", "phone · email", "2"]].map(([n, l, c, p]) => (
                <tr key={n}>
                  <td className="px-4 py-2.5"><span className="mr-2 inline-flex h-7 w-7 items-center justify-center rounded-md bg-indigo-100 text-xs font-semibold text-indigo-700">{n[0]}</span>{n}</td>
                  <td className="px-4 py-2.5 text-slate-500">{l}</td>
                  <td className="px-4 py-2.5 text-slate-500">{c}</td>
                  <td className="px-4 py-2.5"><span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">{p}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-slate-100 px-4 py-2 text-[11px] text-slate-400">Illustration with made-up names. Log in to see the real database.</p>
        </div>
      </section>

      <section className="bg-[#f6f7fb] py-16 text-slate-900">
        <div className="mx-auto max-w-6xl px-6">
          <h2 className="text-center text-2xl font-semibold tracking-tight">Everything about a local business, in one place</h2>
          <div className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map((f) => (
              <div key={f.title} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="font-semibold">{f.title}</div>
                <p className="mt-1 text-sm text-slate-600">{f.text}</p>
              </div>
            ))}
          </div>
          <div className="mt-10 text-center">
            <Link href="/signup" className="rounded-xl bg-indigo-600 px-6 py-3 font-semibold text-white shadow hover:bg-indigo-700">Get started</Link>
          </div>
        </div>
      </section>

      <footer className="py-6 text-center text-xs text-slate-400">BusinessEnrich · data from public listings and business websites</footer>
    </div>
  );
}
