import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

type FS = { id: number; business_id: number; field: string; value: string; source: string; note: string;
  is_current: boolean; collected_at: string; businesses: { name: string; suburb: string | null; state: string | null } | null };

// Read-only: fields where Google and Overture had different values when the rows were merged.
// The value shown on the company (✓) is kept; the other one is stored, never thrown away.
export default async function Conflicts({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const field = typeof sp.field === "string" ? sp.field.replace(/[^a-z_0-9]/g, "").slice(0, 40) : "";
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the admin layout already checked login + admin

  let q = supabase.from("field_sources")
    .select("id, business_id, field, value, source, note, is_current, collected_at, businesses(name, suburb, state)")
    .ilike("note", "%conflict%");
  if (field) q = q.eq("field", field);
  const res = await q.order("business_id").order("field").order("is_current", { ascending: false }).range(0, 1999);
  const rows = (res.data ?? []) as unknown as FS[];

  // group: business -> field -> values
  const groups = new Map<number, { name: string; place: string; fields: Map<string, FS[]> }>();
  const fieldCount = new Map<string, number>();
  for (const r of rows) {
    const g: { name: string; place: string; fields: Map<string, FS[]> } = groups.get(r.business_id) ?? { name: r.businesses?.name ?? `#${r.business_id}`,
      place: [r.businesses?.suburb, r.businesses?.state].filter(Boolean).join(", "), fields: new Map() };
    const list = g.fields.get(r.field) ?? [];
    if (!list.some((x) => x.value === r.value && x.source === r.source)) list.push(r);
    g.fields.set(r.field, list);
    groups.set(r.business_id, g);
  }
  for (const g of groups.values()) for (const f of g.fields.keys()) fieldCount.set(f, (fieldCount.get(f) ?? 0) + 1);

  return (
    <main className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Conflicts</h1>
        <p className="text-sm text-slate-500">
          {groups.size.toLocaleString()} companies where Google and Overture gave a different value. The ✓ value is shown on the
          company (Google wins on a merge); the other value is kept here, nothing is thrown away.
        </p>
      </header>

      <nav className="flex flex-wrap gap-1.5 text-xs">
        <Link href="/admin/conflicts" className={`rounded-full border px-2.5 py-0.5 ${!field ? "border-indigo-300 bg-indigo-50 text-indigo-700" : "border-slate-200 bg-white text-slate-600"}`}>all fields</Link>
        {[...fieldCount].sort((a, b) => b[1] - a[1]).map(([f, c]) => (
          <Link key={f} href={`/admin/conflicts?field=${f}`}
                className={`rounded-full border px-2.5 py-0.5 ${field === f ? "border-indigo-300 bg-indigo-50 text-indigo-700" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}>
            {f.replace(/_/g, " ")} <span className="text-slate-400">{c}</span>
          </Link>
        ))}
      </nav>

      {res.error && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">Could not read: {res.error.message}</div>}

      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="border-b border-slate-200 bg-slate-50/80 text-left text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            <tr><th className="px-4 py-2.5">Company</th><th className="px-4 py-2.5">Field</th><th className="px-4 py-2.5">Shown (kept)</th><th className="px-4 py-2.5">Other value</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {[...groups].flatMap(([bid, g]) => [...g.fields].map(([f, vals], i) => {
              const kept = vals.filter((v) => v.is_current);
              const other = vals.filter((v) => !v.is_current);
              return (
                <tr key={`${bid}-${f}`} className="align-top">
                  <td className="px-4 py-2">
                    {i === 0 && <><Link href={`/companies/${bid}`} className="font-medium text-indigo-700 hover:underline">{g.name}</Link>
                      <div className="text-xs text-slate-400">{g.place}</div></>}
                  </td>
                  <td className="px-4 py-2 text-slate-600">{f.replace(/_/g, " ")}</td>
                  <td className="break-all px-4 py-2">{kept.map((v) => <div key={v.id}>✓ {v.value} <span className="text-xs text-slate-400">{v.source}</span></div>)}</td>
                  <td className="break-all px-4 py-2 text-slate-600">{other.map((v) => <div key={v.id}>{v.value} <span className="text-xs text-slate-400">{v.source}</span></div>)}</td>
                </tr>
              );
            }))}
            {!groups.size && !res.error && <tr><td colSpan={4} className="px-4 py-10 text-center text-slate-500">No conflict.</td></tr>}
          </tbody>
        </table>
      </div>
    </main>
  );
}
