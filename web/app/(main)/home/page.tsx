import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import { Avatar, SourceBadge, Stars } from "@/components/companies/Bits";
import { Icon } from "@/components/shell/Sidebar";

export const dynamic = "force-dynamic";

type Dash = {
  companies: number; people: number; with_email: number; with_people: number;
  by_state: { country: string; state: string; companies: number }[];
  top_keywords: { keyword_id: number; keyword: string; google_rows: number; overture_rows: number }[];
};
type Rich = { id: number; name: string; suburb: string | null; state: string | null; source: string; rating: number | null;
  review_count: number | null; google_category: string | null; final_categories: { name: string } | null; people: { count: number }[] };

const n = (x: number | null | undefined) => (x ?? 0).toLocaleString();

export default async function Home() {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env and login
  const { data: auth } = await supabase.auth.getClaims();
  const email = (auth?.claims as { email?: string } | undefined)?.email ?? "";
  const [admin, dashRes, richRes] = await Promise.all([
    isAdmin(supabase),
    supabase.rpc("app_dashboard"),
    // the most complete profiles: companies with people found on their own website, most reviewed first
    supabase.from("businesses")
      .select("id, name, suburb, state, source, rating, review_count, google_category, final_categories(name), people(count), pf:people!inner()")
      .is("merged_into_id", null)
      .eq("people.is_person", true).is("people.duplicate_of", null)      // only real people (P2)
      .eq("pf.is_person", true).is("pf.duplicate_of", null)
      .order("review_count", { ascending: false, nullsFirst: false }).limit(6),
  ]);
  const d = (dashRes.data ?? null) as Dash | null;
  const rich = (richRes.data ?? []) as unknown as Rich[];
  const first = email.split("@")[0].split(/[._-]/)[0];
  const hello = first ? first[0].toUpperCase() + first.slice(1) : "";

  const actions = [
    { href: "/companies", icon: "building" as const, title: "Find companies", text: "Filter by keyword, category, place, contacts and more." },
    { href: "/people", icon: "users" as const, title: "Find people", text: "Owners, directors, managers: with the page that names them." },
    { href: "/dashboard", icon: "chart" as const, title: "Dashboard", text: "What is in the database and how complete it is." },
    ...(admin ? [
      { href: "/admin/collect", icon: "map" as const, title: "Collect & run jobs", text: "How complete each keyword and place is, and start a Google / Overture job." },
      { href: "/admin/keywords", icon: "tag" as const, title: "Keywords", text: "Keyword profiles: which categories and names count for a keyword." },
    ] : []),
  ];

  return (
    <div className="space-y-6">
      {/* hero + search */}
      <section className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-[#0b1430] via-[#16205a] to-[#3b2a8f] px-8 py-10 text-white shadow-sm">
        <div className="absolute -right-16 -top-16 h-64 w-64 rounded-full bg-indigo-400/20 blur-3xl" aria-hidden="true" />
        <p className="text-sm text-indigo-200">Welcome back{hello ? `, ${hello}` : ""}</p>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">Find local businesses and the people who run them</h1>
        <p className="mt-1 text-sm text-indigo-100/80">
          {d ? <>{n(d.companies)} companies · {n(d.people)} people · {n(d.with_email)} with an email</> : "Your local business database"}
        </p>
        <form method="get" action="/companies" className="mt-6 flex max-w-2xl gap-2">
          <input type="hidden" name="f" value="1" />
          <input type="hidden" name="bl" value="0" />
          <div className="flex flex-1 items-center gap-2 rounded-xl bg-white px-4 shadow-lg">
            <svg viewBox="0 0 24 24" className="h-5 w-5 text-slate-400" fill="none" stroke="currentColor" strokeWidth={2} aria-hidden="true">
              <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
            </svg>
            <input name="q" placeholder="Search a company name or website…" autoFocus
                   className="w-full bg-transparent py-3 text-base text-slate-900 placeholder:text-slate-400 focus:outline-none" />
          </div>
          <button className="rounded-xl bg-indigo-500 px-5 text-sm font-semibold text-white shadow-lg hover:bg-indigo-400">Search</button>
        </form>
        {d && d.top_keywords.length > 0 && (
          <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-indigo-200">Popular:</span>
            {d.top_keywords.slice(0, 6).map((k) => (
              <Link key={k.keyword_id} href={`/companies?f=1&bl=0&kw=${k.keyword_id}`}
                    className="rounded-full bg-white/10 px-3 py-1 text-white ring-1 ring-white/20 hover:bg-white/20">{k.keyword}</Link>
            ))}
          </div>
        )}
      </section>

      {/* quick actions */}
      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {actions.map((a) => (
          <Link key={a.href} href={a.href}
                className="group rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md">
            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 group-hover:bg-indigo-600 group-hover:text-white">
              <Icon name={a.icon} className="h-5 w-5" />
            </span>
            <div className="mt-3 font-medium text-slate-900">{a.title} <span className="text-slate-300 group-hover:text-indigo-500">→</span></div>
            <p className="mt-0.5 text-xs text-slate-500">{a.text}</p>
          </Link>
        ))}
      </section>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        {/* richest profiles */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <header className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
            <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Most complete profiles</h2>
            <Link href="/companies?f=1&bl=0&people=1&sort=reviews" className="text-xs text-indigo-600 hover:underline">See all with people</Link>
          </header>
          <ul className="divide-y divide-slate-100">
            {rich.map((r) => (
              <li key={r.id}>
                <Link href={`/companies/${r.id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-indigo-50/40">
                  <Avatar name={r.name} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium text-slate-900">{r.name}</div>
                    <div className="truncate text-xs text-slate-500">
                      {r.final_categories?.name ?? r.google_category ?? ""}{r.suburb ? ` · ${r.suburb}, ${r.state}` : ""}
                    </div>
                  </div>
                  <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700">{r.people?.[0]?.count ?? 0} people</span>
                  <Stars rating={r.rating} count={r.review_count} />
                  <SourceBadge source={r.source} />
                </Link>
              </li>
            ))}
            {!rich.length && <li className="px-4 py-8 text-center text-sm text-slate-400">No company with people yet.</li>}
          </ul>
        </section>

        {/* browse by place */}
        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <header className="border-b border-slate-100 px-4 py-2.5">
            <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Browse by place</h2>
          </header>
          <ul className="divide-y divide-slate-100">
            {(d?.by_state ?? []).slice(0, 8).map((s) => (
              <li key={s.country + s.state}>
                <Link href={`/companies?f=1&bl=0&country=${s.country}&state=${encodeURIComponent(s.state)}`}
                      className="flex items-center px-4 py-2.5 text-sm hover:bg-indigo-50/40">
                  <span className="text-slate-800">{s.state}</span>
                  <span className="ml-1.5 text-xs text-slate-400">{s.country}</span>
                  <span className="ml-auto tabular-nums text-slate-600">{n(s.companies)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {dashRes.error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read the numbers: {dashRes.error.message}</p>}
    </div>
  );
}
