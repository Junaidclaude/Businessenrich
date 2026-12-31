import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import { likeText } from "@/lib/companies";
import { RESULT } from "@/lib/peopleEmail";
import { SAVED_SOURCE } from "@/lib/peopleSources";
import { sizeText } from "@/lib/companySize";

// Companies & people: company -> how many people -> each person (title, level, where found, best email).

type SP = Record<string, string | string[] | undefined>;
type Person = {
  id: number; name: string; title: string; seniority: string; source: string; linkedin_url: string | null;
  evidence_url: string; email: string | null; email_score: number | null; email_status: string;
};
type Company = {
  id: number; name: string; website_url: string | null; country: string | null; suburb: string | null; people: Person[];
  company_size: string | null; linkedin_members: number | null;
};

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();
const card = "rounded-xl border border-slate-200 bg-white shadow-sm";
const th = "px-2 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const td = "border-t border-slate-100 px-2 py-1.5 align-top";
const SIZE = 25;
const LEVEL: Record<string, number> = { founder: 0, owner: 1, c_suite: 2, partner: 3, director: 4, head: 5, manager: 6, senior: 7, entry: 8, staff: 9, unknown: 10 };

export default async function CompaniesPeopleTab({ supabase, sp }: { supabase: SupabaseClient; sp: SP }) {
  const q = one(sp.q).slice(0, 80);
  const companyId = Number(one(sp.company)) || 0;
  const page = Math.max(1, Number(one(sp.page)) || 1);
  let query = supabase.from("businesses")
    .select("id, name, website_url, country, suburb, company_size, linkedin_members, pf:people!inner(), people(id, name, title, seniority, source, linkedin_url, evidence_url, email, email_score, email_status)", { count: "exact" })
    .is("merged_into_id", null).eq("pf.is_person", true).is("pf.duplicate_of", null)
    .eq("people.is_person", true).is("people.duplicate_of", null);
  if (companyId) query = query.eq("id", companyId);
  else if (q) query = query.ilike("name", `%${likeText(q)}%`);
  const { data, count, error } = await query.order("name").order("id").range((page - 1) * SIZE, page * SIZE - 1);
  const companies = (data ?? []) as unknown as Company[];
  const pages = Math.max(1, Math.ceil((count ?? 0) / SIZE));
  const href = (p: number) => `/admin/people-finder?tab=companies${q ? `&q=${encodeURIComponent(q)}` : ""}&page=${p}`;

  return (
    <div className="space-y-3">
      <form className="flex gap-2" action="/admin/people-finder">
        <input type="hidden" name="tab" value="companies" />
        <input name="q" defaultValue={q} placeholder="Company name" className="w-72 rounded-lg border border-slate-200 px-3 py-1.5 text-sm" />
        <button className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">Search</button>
        {(q !== "" || companyId > 0) && <Link href="/admin/people-finder?tab=companies" className="px-2 py-1.5 text-sm text-slate-500 hover:text-slate-800">Clear</Link>}
      </form>
      {error && <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{error.message}</p>}
      <p className="text-xs text-slate-500">{(count ?? 0).toLocaleString()} compan{count === 1 ? "y" : "ies"} with people</p>
      <div className="space-y-2">
        {companies.map((c) => {
          const people = [...c.people].sort((a, b) => (LEVEL[a.seniority] ?? 10) - (LEVEL[b.seniority] ?? 10) || a.name.localeCompare(b.name));
          const withEmail = people.filter((p) => p.email).length;
          return (
            <details key={c.id} open={!!companyId} className={card}>
              <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                <span>
                  <span className="font-medium text-slate-900">{c.name}</span>
                  <span className="ml-2 text-xs text-slate-400">{[c.suburb, c.country].filter(Boolean).join(", ")}</span>
                </span>
                <span className="text-xs text-slate-500">
                  <b className="font-semibold text-slate-800">{people.length}</b> people{withEmail ? ` · ${withEmail} with email` : ""}
                  {sizeText(c) && <span className="ml-2 text-slate-400">({sizeText(c)})</span>}
                </span>
              </summary>
              <div className="overflow-x-auto border-t border-slate-100 px-2 pb-2">
                {c.website_url && <a href={c.website_url} target="_blank" rel="noreferrer" className="ml-2 mt-2 inline-block text-xs text-indigo-700 hover:underline">{c.website_url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</a>}
                {c.website_url && withEmail < people.length && <Link href={`/admin/people-finder?tab=email&q=${encodeURIComponent(c.name)}`} className="ml-3 mt-2 inline-block text-xs text-indigo-700 hover:underline">Find emails →</Link>}
                <table className="w-full text-sm">
                  <thead><tr><th className={th}>Name</th><th className={th}>Title</th><th className={th}>Level</th><th className={th}>Found on</th><th className={th}>Email</th></tr></thead>
                  <tbody>
                    {people.map((p) => (
                      <tr key={p.id}>
                        <td className={td}>
                          {p.name}
                          {p.linkedin_url && <a href={p.linkedin_url} target="_blank" rel="noreferrer" className="ml-1.5 text-[11px] text-indigo-700 hover:underline">LinkedIn</a>}
                        </td>
                        <td className={`${td} text-slate-600`}>{p.title || "—"}</td>
                        <td className={`${td} text-xs text-slate-500`}>{p.seniority === "unknown" ? "—" : p.seniority.replace("_", "-")}</td>
                        <td className={`${td} text-xs text-slate-500`}>
                          {p.evidence_url ? <a href={p.evidence_url} target="_blank" rel="noreferrer" className="hover:underline">{SAVED_SOURCE[p.source] ?? p.source}</a> : (SAVED_SOURCE[p.source] ?? p.source)}
                        </td>
                        <td className={td}>
                          {p.email ? <span className="font-mono text-xs">{p.email}{p.email_score != null && <span className="ml-1.5 rounded bg-slate-100 px-1 font-sans text-[11px] text-slate-600">{p.email_score}</span>}</span> : <span className="text-xs text-slate-400">—</span>}
                          {p.email_status && <div className="text-[11px] text-slate-500">{RESULT[p.email_status]?.text ?? p.email_status}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          );
        })}
      </div>
      {pages > 1 && !companyId && (
        <div className="flex items-center gap-3 text-sm">
          {page > 1 && <Link href={href(page - 1)} className="text-indigo-700 hover:underline">← Previous</Link>}
          <span className="text-slate-500">Page {page} of {pages}</span>
          {page < pages && <Link href={href(page + 1)} className="text-indigo-700 hover:underline">Next →</Link>}
        </div>
      )}
    </div>
  );
}
