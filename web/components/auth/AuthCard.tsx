import Link from "next/link";

// Frame of the Log in / Sign up pages: brand panel on the left, the form card on the right.
export default function AuthCard({ title, subtitle, children, footer }: {
  title: string; subtitle: string; children: React.ReactNode; footer: React.ReactNode;
}) {
  return (
    <div className="grid min-h-screen lg:grid-cols-2">
      <aside className="relative hidden overflow-hidden bg-[#0b1430] p-10 text-white lg:flex lg:flex-col">
        <div className="pointer-events-none absolute -left-20 top-1/3 h-80 w-80 rounded-full bg-indigo-500/30 blur-3xl" aria-hidden="true" />
        <Link href="/" className="relative flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-400 to-violet-600 text-sm font-bold">B</span>
          <span className="font-semibold">BusinessEnrich</span>
        </Link>
        <div className="relative mt-auto">
          <h2 className="text-3xl font-semibold tracking-tight">Local businesses and the people who run them.</h2>
          <ul className="mt-6 space-y-2 text-sm text-slate-300">
            <li>✓ Google listings and Overture places, merged</li>
            <li>✓ People with the page that names them</li>
            <li>✓ Published contacts only, never guessed</li>
            <li>✓ Filter by keyword, place and contacts, export to CSV</li>
          </ul>
        </div>
      </aside>
      <main className="flex items-center justify-center bg-[#f6f7fb] p-6">
        <div className="w-full max-w-sm">
          <Link href="/" className="mb-6 flex items-center gap-2 lg:hidden">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-400 to-violet-600 text-sm font-bold text-white">B</span>
            <span className="font-semibold">BusinessEnrich</span>
          </Link>
          <div className="rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
            <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
            <p className="mt-1 text-sm text-slate-500">{subtitle}</p>
            <div className="mt-6">{children}</div>
          </div>
          <div className="mt-4 text-center text-sm text-slate-600">{footer}</div>
        </div>
      </main>
    </div>
  );
}

export const inputCls = "mt-1 w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
export const buttonCls = "w-full rounded-lg bg-indigo-600 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50";
