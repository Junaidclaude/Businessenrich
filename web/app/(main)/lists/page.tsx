import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { createList, deleteList, renameList } from "./actions";

export const dynamic = "force-dynamic";

type L = { id: number; name: string; kind: "companies" | "people"; note: string; items: number; created_at: string; updated_at: string };
const day = (v: string) => new Date(v).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" });

export default async function Lists({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const msg = (Array.isArray(sp.msg) ? sp.msg[0] : sp.msg ?? "").slice(0, 200);
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env and login
  const { data, error } = await supabase.from("my_lists").select("*").order("updated_at", { ascending: false });
  const lists = (data ?? []) as L[];
  const box = "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";

  const section = (kind: "companies" | "people", title: string) => {
    const mine = lists.filter((l) => l.kind === kind);
    const open = (l: L) => (kind === "companies" ? `/companies?f=1&bl=0&list=${l.id}` : `/people?list=${l.id}`);
    return (
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <h2 className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">
          {title} · {mine.length}
        </h2>
        {mine.length === 0 ? (
          <p className="px-4 py-6 text-sm text-slate-500">
            No {kind} lists yet. Open <Link href={`/${kind}`} className="text-indigo-600 underline">{kind === "companies" ? "Companies" : "People"}</Link>,
            tick some rows and choose “Save to → New list”.
          </p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {mine.map((l) => (
              <li key={l.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <Link href={open(l)} className="font-semibold text-slate-900 hover:text-indigo-700">{l.name}</Link>
                  <div className="text-xs text-slate-500">
                    <b className="text-slate-700">{Number(l.items).toLocaleString()}</b> {kind} · updated {day(l.updated_at)} · created {day(l.created_at)}
                  </div>
                </div>
                <Link href={open(l)} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">Open</Link>
                <a href={`/${kind}/export?list=${l.id}${kind === "companies" ? "&f=1&bl=0" : ""}`}
                   className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium shadow-sm hover:bg-slate-50">Export CSV</a>
                <details className="relative">
                  <summary className="cursor-pointer list-none rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm shadow-sm hover:bg-slate-50">Rename / delete</summary>
                  <div className="absolute right-0 z-20 mt-1 w-72 space-y-3 rounded-xl border border-slate-200 bg-white p-3 shadow-lg">
                    <form action={renameList} className="flex gap-2">
                      <input type="hidden" name="id" value={l.id} />
                      <input name="name" defaultValue={l.name} maxLength={80} required className={`${box} min-w-0 flex-1`} />
                      <button className="rounded-lg bg-slate-900 px-3 text-sm font-semibold text-white">Save</button>
                    </form>
                    <form action={deleteList} className="space-y-2 border-t border-slate-100 pt-3">
                      <input type="hidden" name="id" value={l.id} />
                      <label className="flex items-start gap-2 text-xs text-slate-600">
                        <input type="checkbox" name="confirm" value="yes" required className="mt-0.5 accent-rose-600" />
                        Yes, delete this list. The {kind} themselves stay in the database.
                      </label>
                      <button className="w-full rounded-lg border border-rose-200 bg-rose-50 py-1.5 text-sm font-semibold text-rose-700 hover:bg-rose-100">Delete list</button>
                    </form>
                  </div>
                </details>
              </li>
            ))}
          </ul>
        )}
      </section>
    );
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Lists</h1>
          <p className="text-sm text-slate-500">Your saved lists of companies and people. Only you can see them.</p>
        </div>
        <form action={createList} className="flex flex-wrap items-center gap-2">
          <input name="name" required maxLength={80} placeholder="New list name" className={`${box} w-56`} />
          <select name="kind" className={box} defaultValue="companies">
            <option value="companies">Companies</option>
            <option value="people">People</option>
          </select>
          <button className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">+ Create list</button>
        </form>
      </header>

      {error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read your lists: {error.message}</div>}
      {msg && <div className={`rounded-lg px-3 py-2 text-sm ${msg.startsWith("Could not") ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-800"}`}>{msg}</div>}

      <div className="grid gap-5 xl:grid-cols-2">
        {section("companies", "Company lists")}
        {section("people", "People lists")}
      </div>
    </div>
  );
}
