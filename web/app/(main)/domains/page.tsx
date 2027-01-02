import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { patternExample } from "@/lib/emailFinder";

export const dynamic = "force-dynamic";

// Domains view: one row per unique company domain (branches of one company share a domain — several shops on
// shop.com.au). Shows the email format(s) saved for the domain, how many branches, people, and people with an
// email. Click a domain to see its branches on the Companies page. The aggregation is the domains_page RPC
// (engine/sql/domains_1.sql); formats come from email_formats (by domain), read as a list so a domain may have more
// than one. Companies without a domain stay on the Companies page.

const SIZE = 50;
const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();

type Row = { domain: string; branches: number; people: number; with_email: number; sample_name: string; total: number };
type Fmt = { domain: string; pattern: string; verified: boolean };

export default async function Domains({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!);
  const sp = await searchParams;
  const q = one(sp.q).slice(0, 80);
  const page = Math.max(1, Number(one(sp.page)) || 1);
  const from = (page - 1) * SIZE;

  const { data, error } = await supabase.rpc("domains_page", { p_q: q, p_limit: SIZE, p_offset: from });
  const rows = (data ?? []) as Row[];
  const total = rows[0]?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / SIZE));

  // the formats saved for the domains shown (a domain may have more than one)
  const byDomain = new Map<string, Fmt[]>();
  if (rows.length) {
    const { data: fmts } = await supabase.from("email_formats").select("domain, pattern, verified, active")
      .in("domain", rows.map((r) => r.domain)).eq("active", true);
    for (const f of (fmts ?? []) as (Fmt & { active: boolean })[]) {
      byDomain.set(f.domain, [...(byDomain.get(f.domain) ?? []), { domain: f.domain, pattern: f.pattern, verified: !!f.verified }]);
    }
  }

  const th = "px-3 py-2.5 text-left text-[11px] font-bold uppercase tracking-wider text-slate-500";
  const td = "border-t border-slate-100 px-3 py-3 align-top";
  const href = (p: Record<string, string | number>) => {
    const u = new URLSearchParams();
    if (q) u.set("q", q);
    for (const [k, v] of Object.entries(p)) v ? u.set(k, String(v)) : u.delete(k);
    return `/domains?${u.toString()}`;
  };

  return (
    <div className="p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold text-slate-900">Domains <span className="ml-1 text-sm font-normal text-slate-500">{total.toLocaleString()} found</span></h1>
        <form method="get" action="/domains" className="flex items-center gap-2">
          <input name="q" defaultValue={q} placeholder="shop.com.au or a company name" autoComplete="off"
                 className="w-72 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100" />
          <button className="rounded-lg bg-slate-800 px-3 py-1.5 text-sm font-semibold text-white hover:bg-slate-900">Search</button>
          {q && <Link href="/domains" className="text-sm text-slate-500 hover:text-slate-800">Clear</Link>}
        </form>
      </div>

      <p className="mb-3 text-xs text-slate-500">One row per company domain. Branches of the same company share a domain — click a domain to see its branches.</p>

      {error && <p className="mb-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{error.message.includes("domains_page") ? "Run engine/sql/domains_1.sql first." : error.message}</p>}

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr><th className={th}>Domain</th><th className={th}>Company</th><th className={th}>Email format</th>
              <th className={`${th} text-right`}>Branches</th><th className={`${th} text-right`}>People</th><th className={`${th} text-right`}>With email</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const fmts = byDomain.get(r.domain) ?? [];
              return (
                <tr key={r.domain} className="hover:bg-indigo-50/40">
                  <td className={td}>
                    <Link href={`/companies?q=${encodeURIComponent(r.domain)}`} className="font-semibold text-indigo-700 hover:underline">{r.domain}</Link>
                  </td>
                  <td className={`${td} text-slate-700`}>
                    <div className="truncate" title={r.sample_name}>{r.sample_name}</div>
                    {r.branches > 1 && <div className="text-[11px] text-slate-400">{r.branches} branches</div>}
                  </td>
                  <td className={td}>
                    {fmts.length ? (
                      <div className="flex flex-wrap gap-1">
                        {fmts.map((f) => (
                          <span key={f.pattern} title={`${f.pattern} — ${patternExample(f.pattern)}`}
                                className="rounded-md bg-slate-50 px-1.5 py-0.5 text-xs ring-1 ring-inset ring-slate-200">
                            <span className="font-mono text-slate-700">{f.pattern}</span>
                            <span className={`ml-1 text-[10px] font-semibold ${f.verified ? "text-emerald-700" : "text-slate-500"}`}>{f.verified ? "verified" : "learned"}</span>
                          </span>
                        ))}
                      </div>
                    ) : <span className="text-slate-300">—</span>}
                  </td>
                  <td className={`${td} text-right tabular-nums text-slate-700`}>{r.branches.toLocaleString()}</td>
                  <td className={`${td} text-right tabular-nums text-slate-700`}>{r.people.toLocaleString()}</td>
                  <td className={`${td} text-right tabular-nums`}>
                    {r.with_email ? <span className="font-semibold text-emerald-700">{r.with_email.toLocaleString()}</span> : <span className="text-slate-300">0</span>}
                  </td>
                </tr>
              );
            })}
            {rows.length === 0 && !error && (
              <tr><td colSpan={6} className="px-4 py-14 text-center text-slate-500">No domain matches.{q && <> <Link href="/domains" className="font-medium text-indigo-600 underline">Clear</Link></>}</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {pages > 1 && (
        <div className="mt-4 flex items-center justify-center gap-4 text-sm">
          {page > 1 && <Link href={href({ page: page - 1 })} className="text-indigo-700 hover:underline">← Previous</Link>}
          <span className="text-slate-500">Page {page} of {pages.toLocaleString()}</span>
          {page < pages && <Link href={href({ page: page + 1 })} className="text-indigo-700 hover:underline">Next →</Link>}
        </div>
      )}
    </div>
  );
}
