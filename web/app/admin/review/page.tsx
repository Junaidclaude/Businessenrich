import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { safeUrl } from "@/lib/companies";
import { SourceBadge } from "@/components/companies/Bits";
import { decideMerge } from "../manage-actions";

export const dynamic = "force-dynamic";

const B = "id, name, source, address, suburb, state, postcode, phone, email, website_url, domain, google_category, " +
          "overture_category, latitude, longitude, merged_into_id, final_categories(name)";
type Biz = Record<string, unknown> & { id: number; name: string; source: string; final_categories: { name: string } | null };
type M = {
  id: number; method: string; score: number | null; distance_m: number | null; status: string; decision: string;
  decision_note: string; note: string; created_at: string; decided_at: string | null;
  g: Biz | null; o: Biz | null;
};

const TABS = {
  todo: { label: "To review", q: (q: Q) => q.eq("status", "review").eq("decision", "") },
  waiting: { label: "Accepted · waiting for engine", q: (q: Q) => q.eq("status", "review").eq("decision", "accept") },
  merged: { label: "Accepted · merged", q: (q: Q) => q.eq("status", "accepted") },
  rejected: { label: "Rejected", q: (q: Q) => q.eq("status", "rejected") },
} as const;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Q = any;

const ROWS: [string, (b: Biz) => string][] = [
  ["Name", (b) => String(b.name ?? "")],
  ["Category", (b) => b.final_categories?.name ?? String(b.google_category || b.overture_category || "")],
  ["Address", (b) => String(b.address ?? "")],
  ["Suburb", (b) => [b.suburb, b.state, b.postcode].filter(Boolean).join(" ")],
  ["Phone", (b) => String(b.phone ?? "")],
  ["Email", (b) => String(b.email ?? "")],
  ["Website", (b) => String(b.website_url ?? "")],
];
const norm = (s: string) => s.toLowerCase().replace(/^https?:\/\/(www\.)?/, "").replace(/[^a-z0-9]/g, "");

export default async function Review({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const tab = (typeof sp.tab === "string" && sp.tab in TABS ? sp.tab : "todo") as keyof typeof TABS;
  const msg = typeof sp.msg === "string" ? sp.msg.slice(0, 300) : "";
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the admin layout already checked login + admin

  const sel = `id, method, score, distance_m, status, decision, decision_note, note, created_at, decided_at, ` +
              `g:businesses!business_merges_survivor_id_fkey(${B}), o:businesses!business_merges_merged_id_fkey(${B})`;
  const [listRes, ...counts] = await Promise.all([
    TABS[tab].q(supabase.from("business_merges").select(sel)).order("id").limit(200),
    ...Object.values(TABS).map((t) => t.q(supabase.from("business_merges").select("id", { count: "exact", head: true }))),
  ]);
  const rows = (listRes.data ?? []) as unknown as M[];

  return (
    <main className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Review queue</h1>
        <p className="text-sm text-slate-500">
          Unsure matches between a Google row and an Overture row. <b>Accept</b> = they are the same business: the engine merges
          them on its next round (Google row survives, nothing deleted, undo possible). <b>Reject</b> = different businesses,
          both stay. The web app only records your decision.
        </p>
      </header>

      <nav className="flex flex-wrap gap-1 rounded-lg border border-slate-200 bg-white p-1 text-sm shadow-sm">
        {(Object.keys(TABS) as (keyof typeof TABS)[]).map((k, i) => (
          <Link key={k} href={`/admin/review?tab=${k}`}
                className={`rounded-md px-3 py-1.5 ${tab === k ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-600 hover:bg-slate-50"}`}>
            {TABS[k].label} <span className="ml-1 rounded bg-slate-100 px-1.5 text-xs text-slate-600">{counts[i].count ?? 0}</span>
          </Link>
        ))}
      </nav>

      {msg && <div className={`rounded-lg p-3 text-sm ${msg.startsWith("error") ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-800"}`}>{msg}</div>}
      {listRes.error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read: {listRes.error.message}</div>}
      {!rows.length && !listRes.error && <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-slate-500">Nothing here.</div>}

      {rows.map((m) => (
        <section key={m.id} className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <header className="flex flex-wrap items-center gap-2 border-b border-slate-100 bg-slate-50/60 px-4 py-2.5 text-sm">
            <b>#{m.id}</b>
            <span className="rounded bg-white px-1.5 text-xs ring-1 ring-slate-200">{m.method === "name_geo" ? "name + distance" : m.method}</span>
            {m.score != null && <span className="text-slate-600">score {Number(m.score).toFixed(2)}</span>}
            {m.distance_m != null && <span className="text-slate-600">· {Math.round(m.distance_m)} m apart</span>}
            <span className="truncate text-xs text-slate-400">{m.note}</span>
            {m.decision_note && <span className="rounded bg-amber-50 px-1.5 text-xs text-amber-800">{m.decision_note}</span>}
          </header>
          <table className="w-full table-fixed text-sm">
            <thead className="text-left text-[11px] uppercase tracking-wide text-slate-400">
              <tr>
                <th className="w-28 px-4 py-2"></th>
                {[m.g, m.o].map((b, i) => (
                  <th key={i} className="px-4 py-2 font-normal normal-case">
                    {b ? <span className="flex items-center gap-2">
                      <SourceBadge source={b.source} />
                      <Link href={`/companies/${b.id}`} className="text-indigo-600 hover:underline">#{b.id}</Link>
                      {b.merged_into_id ? <span className="text-xs text-amber-700">merged into #{String(b.merged_into_id)}</span> : null}
                    </span> : "—"}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {ROWS.map(([label, get]) => {
                const a = m.g ? get(m.g) : "", b = m.o ? get(m.o) : "";
                const diff = a && b && norm(a) !== norm(b);
                return (
                  <tr key={label} className="align-top">
                    <td className="px-4 py-1.5 text-slate-500">{label}</td>
                    {[a, b].map((v, i) => (
                      <td key={i} className={`break-words px-4 py-1.5 ${diff ? "bg-amber-50/70" : ""} ${v ? "text-slate-800" : "text-slate-300"}`}>
                        {label === "Website" && safeUrl(v) ? <a href={safeUrl(v)!} target="_blank" rel="noopener noreferrer" className="text-indigo-600 hover:underline">{v.replace(/^https?:\/\//, "")}</a> : v || "—"}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 px-4 py-2.5">
            <span className="mr-auto text-xs text-slate-400">yellow = the two rows have different values</span>
            {m.status === "review" && m.decision === "" && <>
              <form action={decideMerge}><input type="hidden" name="id" value={m.id} /><input type="hidden" name="tab" value={tab} />
                <button name="decision" value="reject" className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm shadow-sm hover:bg-slate-50">✕ Different businesses</button></form>
              <form action={decideMerge}><input type="hidden" name="id" value={m.id} /><input type="hidden" name="tab" value={tab} />
                <button name="decision" value="accept" className="rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm hover:bg-indigo-700">✓ Same business: merge</button></form>
            </>}
            {((m.status === "review" && m.decision === "accept") || m.status === "rejected") && (
              <form action={decideMerge}><input type="hidden" name="id" value={m.id} /><input type="hidden" name="tab" value={tab} />
                <button name="decision" value="" className="rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm shadow-sm hover:bg-slate-50">↺ Undo decision</button></form>
            )}
            {m.status === "accepted" && <span className="text-xs text-slate-500">merged · undo with: python engine/merge_apply.py --undo {m.id}</span>}
          </footer>
        </section>
      ))}
    </main>
  );
}
