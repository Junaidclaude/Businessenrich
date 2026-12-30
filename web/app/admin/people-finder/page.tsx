import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import FindPeopleTab from "./_parts/FindPeopleTab";
import FindEmailTab from "./_parts/FindEmailTab";
import CompaniesPeopleTab from "./_parts/CompaniesPeopleTab";

export const dynamic = "force-dynamic";
// Find emails reads public profiles (and each company's pages once) for up to 25 people in one click
export const maxDuration = 120;

// Admin > People finder (Apollo-style): find the people of your companies, then their emails.
//   Find people          choose HOW (company website / LinkedIn company page / a government register + country) and
//                        WHICH companies (the Companies page's filters), start; the server runs it (LinkedIn: your PC)
//   Find email           the best email of those people (Email finder searches; only what is needed is asked)
//   Companies & people   company -> how many people -> each person (title, level, where found, email)
// The tables: engine/sql/people_find_1.sql, people_find_2.sql. The runner: engine/people_find.py.
const TABS = [
  { key: "find", label: "Find people" },
  { key: "email", label: "Find email" },
  { key: "companies", label: "Companies & people" },
] as const;

type SP = Record<string, string | string[] | undefined>;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();

export default async function PeopleFinderPage({ searchParams }: { searchParams: Promise<SP> }) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!);
  const sp = await searchParams;
  const tab = TABS.some((t) => t.key === one(sp.tab)) ? one(sp.tab) : "find";
  const msg = one(sp.msg).slice(0, 300), err = one(sp.err).slice(0, 300);

  const [check, people, companies] = await Promise.all([
    supabase.from("people_find_jobs").select("id", { head: true, count: "exact" }),
    supabase.from("people").select("id", { head: true, count: "exact" }).eq("is_person", true).is("duplicate_of", null),
    supabase.from("businesses").select("id, pf:people!inner()", { head: true, count: "exact" })
      .is("merged_into_id", null).eq("pf.is_person", true).is("pf.duplicate_of", null),
  ]);
  if (check.error && /does not exist|schema cache|could not find/i.test(check.error.message)) {
    return (
      <main className="space-y-3">
        <h1 className="text-xl font-semibold text-slate-900">People finder</h1>
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          The database tables for this page are not there yet. Run <code className="rounded bg-amber-100 px-1">python engine/run_sql.py engine/sql/people_find_1.sql --apply</code>, then reload.
        </div>
      </main>
    );
  }

  return (
    <main className="space-y-4">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">People finder</h1>
        <p className="text-sm text-slate-500">
          <b className="font-semibold text-slate-700">{(people.count ?? 0).toLocaleString()}</b> people at {(companies.count ?? 0).toLocaleString()} companies
        </p>
      </header>
      <nav className="flex gap-1 border-b border-slate-200" aria-label="People finder sections">
        {TABS.map((t) => (
          <Link key={t.key} href={`/admin/people-finder?tab=${t.key}`} aria-current={tab === t.key ? "page" : undefined}
                className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium transition ${tab === t.key ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-800"}`}>
            {t.label}
          </Link>
        ))}
      </nav>
      {msg && <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{msg}</p>}
      {err && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{err}</p>}
      {tab === "find" ? <FindPeopleTab supabase={supabase} sp={sp} />
        : tab === "email" ? <FindEmailTab supabase={supabase} sp={sp} />
        : <CompaniesPeopleTab supabase={supabase} sp={sp} />}
    </main>
  );
}
