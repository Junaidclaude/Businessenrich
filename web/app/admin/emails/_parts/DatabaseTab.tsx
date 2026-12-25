import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import ValidateBar from "@/components/admin/ValidateBar";
import { RowCheck, SelectAll } from "@/components/lists/ListBar";
import { applyFilters } from "@/lib/companiesQuery";
import type { CompanyFilters } from "@/lib/companies";
import { dbFilters, dbHref, dbSelect } from "@/lib/emailDb";
import { EMAIL_FILTERS, JOB_SELECT, MAILBOX_NOTE, MATCH_FILTERS, mailboxTested, mainReason, type EmailFilter, type MatchFilter, type VerifyJob } from "@/lib/emailCheck";
import { stopVerifyJob, validateCompanies } from "../actions";
import { MatchCell, ScoreCell } from "./steps";
import { Bar, JobPill, Kpi, OfflineNote, Pager, ReasonChip, StackBar, StatusBadge, card, label, n, pct, td, th, when } from "./ui";

type SP = Record<string, string | string[] | undefined>;
type Row = {
  id: number; name: string; domain: string | null; email: string | null; emails: string[] | null;
  eb: { email: string; status: string; score: number; checked_at: string; emails: number; business_match: string | null; match_score: number | null } | null;
};
const PAGE = 25;
const sel = "w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-800 shadow-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";

export default async function DatabaseTab({ supabase, sp, online }: { supabase: SupabaseClient; sp: SP; online: boolean }) {
  const f = dbFilters(sp);
  const page = Math.max(1, Math.min(10000, Number.parseInt(String(Array.isArray(sp.page) ? sp.page[0] : sp.page ?? "1"), 10) || 1));
  const withEs = (es: string): CompanyFilters => ({ ...f, es });
  const count = (es: string) =>
    applyFilters(supabase.from("businesses").select(dbSelect(withEs(es), true), { count: "exact", head: true }), withEs(es));

  const [rowsRes, allRes, vRes, uvRes, rRes, iRes, kRes, uRes, sRes, kwRes, cgRes, subRes, locRes, jobsRes] = await Promise.all([
    applyFilters(supabase.from("businesses").select(dbSelect(f), { count: "exact" }), f)
      .order("name").order("id").range((page - 1) * PAGE, page * PAGE - 1),
    count(""), count("verified"), count("unverified"), count("risky"), count("invalid"), count("unknown"),
    f.bm ? Promise.resolve({ count: 0, error: null }) : count("unchecked"),     // an email not checked yet has no business match
    count("suppressed"),
    supabase.from("keyword_summary").select("keyword_id, keyword, google_rows, overture_rows")
      .or("google_rows.gt.0,overture_rows.gt.0").order("keyword").limit(500),
    supabase.from("category_groups").select("id, name").order("sort"),
    f.grp ? supabase.from("category_items").select("id, name").eq("group_id", f.grp).order("sort").limit(1000)
          : Promise.resolve({ data: null, error: null }),
    supabase.rpc("engine_location_groups"),
    supabase.from("email_verify_jobs").select(JOB_SELECT).eq("kind", "companies").in("status", ["queued", "running"]).order("id"),
  ]);
  const rows = (rowsRes.data ?? []) as unknown as Row[];
  const total = rowsRes.count ?? 0;
  const all = allRes.count ?? 0, verified = vRes.count ?? 0, unverified = uvRes.count ?? 0, risky = rRes.count ?? 0;
  const invalid = iRes.count ?? 0, unknown = kRes.count ?? 0, unchecked = uRes.count ?? 0, suppressed = sRes.count ?? 0;
  const old = Math.max(0, all - verified - unverified - risky - invalid - unknown - unchecked - suppressed);   // checked with older rules
  const keywords = (kwRes.data ?? []) as { keyword_id: number; keyword: string; google_rows: number; overture_rows: number }[];
  const groups = (cgRes.data ?? []) as { id: string; name: string }[];
  const subs = (subRes.data ?? []) as { id: string; name: string }[];
  const locs = (locRes.data ?? []) as { country: string; state: string }[];
  const countries = [...new Set(locs.map((g) => g.country))].sort();
  const states = [...new Set(locs.filter((g) => !f.country || g.country === f.country).map((g) => g.state))].sort();
  const jobs = (jobsRes.data ?? []) as unknown as VerifyJob[];
  const errors = [rowsRes.error?.message, allRes.error?.message, kwRes.error?.message, jobsRes.error?.message].filter(Boolean);

  // main reason of each row's best email
  const ids = rows.map((r) => r.id);
  const reasons = new Map<number, string>();
  const scoreOf = new Map<number, { reasons: string[]; rel: string }>();     // the best email's reasons: its score lines
  if (ids.length) {
    const { data } = await supabase.from("email_checks").select("business_id, email, status, reasons, domain_rel").in("business_id", ids).eq("is_current", true);
    for (const c of (data ?? []) as { business_id: number; email: string; status: string; reasons: string[]; domain_rel: string }[]) {
      const best = rows.find((r) => r.id === c.business_id)?.eb?.email;
      if (!reasons.has(c.business_id) || c.email === best) {
        reasons.set(c.business_id, mainReason(c.reasons, c.status));
        scoreOf.set(c.business_id, { reasons: c.reasons ?? [], rel: c.domain_rel ?? "" });
      }
    }
  }

  const kwName = keywords.find((k) => String(k.keyword_id) === f.kw)?.keyword ?? (f.kw ? `#${f.kw}` : "");
  const grpName = groups.find((g) => g.id === f.grp)?.name ?? f.grp;
  const catName = subs.find((s) => s.id === f.cat)?.name ?? f.cat;
  const scope = [kwName && `Keyword: ${kwName}`, grpName && `Category: ${grpName}`, catName && `Subcategory: ${catName}`,
    f.country, f.state, f.bm && `Business match: ${MATCH_FILTERS[f.bm as MatchFilter]}`, f.q && `“${f.q}”`].filter(Boolean).join(" · ");
  const query = dbHref(f).split("?")[1] ?? "";
  const back = dbHref(f, { page });

  return (
    <div className="space-y-3">
      {jobs.length > 0 && <div className="flex justify-end"><AutoRefresh seconds={4} /></div>}

      {/* ---------------- filters (plain GET form: they live in the URL) ---------------- */}
      <form method="get" action="/admin/emails" className={`${card} grid gap-2 p-3 sm:grid-cols-2 lg:grid-cols-8`}>
        <input type="hidden" name="tab" value="database" />
        <label className={`${label} lg:col-span-2`}>Keyword
          <select name="kw" defaultValue={f.kw} className={`${sel} mt-1 normal-case tracking-normal`}>
            <option value="">Any keyword</option>
            {keywords.map((k) => <option key={k.keyword_id} value={k.keyword_id}>{k.keyword} ({n(k.google_rows + k.overture_rows)})</option>)}
          </select>
        </label>
        <label className={label}>Category
          <select name="grp" defaultValue={f.grp} className={`${sel} mt-1 normal-case tracking-normal`}>
            <option value="">Any</option>
            {groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
          </select>
        </label>
        <label className={label}>Subcategory
          <select name="cat" defaultValue={f.cat} disabled={!f.grp} className={`${sel} mt-1 normal-case tracking-normal disabled:bg-slate-50 disabled:text-slate-400`}>
            <option value="">{f.grp ? "Any" : "pick a category"}</option>
            {subs.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <label className={label}>Country / state
          <div className="mt-1 flex gap-1">
            <select name="country" defaultValue={f.country} className={`${sel} normal-case tracking-normal`}>
              <option value="">Any</option>
              {countries.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            <select name="state" defaultValue={f.state} className={`${sel} normal-case tracking-normal`}>
              <option value="">Any</option>
              {states.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
        </label>
        <label className={label}>Email status
          <select name="es" defaultValue={f.es} className={`${sel} mt-1 normal-case tracking-normal`}>
            <option value="">Any</option>
            {(Object.keys(EMAIL_FILTERS) as EmailFilter[]).map((k) => <option key={k} value={k}>{EMAIL_FILTERS[k]}</option>)}
          </select>
        </label>
        <label className={label}>Business match
          <select name="bm" defaultValue={f.bm} className={`${sel} mt-1 normal-case tracking-normal`}>
            <option value="">Any</option>
            {(Object.keys(MATCH_FILTERS) as MatchFilter[]).map((k) => <option key={k} value={k}>{MATCH_FILTERS[k]}</option>)}
          </select>
        </label>
        <div className="flex items-end gap-1">
          <input name="q" defaultValue={f.q} placeholder="Company…" className={sel} />
          <button className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700">Apply</button>
        </div>
        {scope && <div className="flex items-center gap-2 text-xs text-slate-500 sm:col-span-2 lg:col-span-8">
          Showing: <b className="font-medium text-slate-700">{scope}</b>
          <Link href="/admin/emails?tab=database" className="font-medium text-indigo-600 hover:underline">clear</Link>
        </div>}
      </form>

      {errors.length > 0 && <div className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{errors.join(" · ")}</div>}

      {/* ---------------- numbers for these filters ---------------- */}
      <div className={`${card} space-y-3 p-3`}>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
          <Kpi title="Companies with email" value={all} sub={scope ? "for these filters" : "all"} href={dbHref(f, { es: "", page: 1 })} active={!f.es} />
          <Kpi title="Verified" status="verified" value={verified} sub={`${pct(verified, all)} · mailbox accepted`} href={dbHref(f, { es: "verified", page: 1 })} active={f.es === "verified"} />
          <Kpi title="Unverified" status="unverified" value={unverified} sub={`${pct(unverified, all)} · mailbox not tested`} href={dbHref(f, { es: "unverified", page: 1 })} active={f.es === "unverified"} />
          <Kpi title="Risky" status="risky" value={risky} sub={`${pct(risky, all)} · accept-all, parked`} href={dbHref(f, { es: "risky", page: 1 })} active={f.es === "risky"} />
          <Kpi title="Invalid" status="invalid" value={invalid} sub={pct(invalid, all)} href={dbHref(f, { es: "invalid", page: 1 })} active={f.es === "invalid"} />
          <Kpi title="Unknown" status="unknown" value={unknown} sub="no clear answer yet" href={dbHref(f, { es: "unknown", page: 1 })} active={f.es === "unknown"} />
          <Kpi title="Not checked yet" status="none" value={unchecked} sub={pct(unchecked, all)} href={dbHref(f, { es: "unchecked", page: 1 })} active={f.es === "unchecked"} />
          <Kpi title="Do not contact" status="suppressed" value={suppressed} sub="no-reply, unsubscribed, DNC list" href={dbHref(f, { es: "suppressed", page: 1 })} active={f.es === "suppressed"} />
        </div>
        <StackBar total={all} parts={[{ key: "verified", value: verified }, { key: "unverified", value: unverified }, { key: "risky", value: risky },
          { key: "invalid", value: invalid }, { key: "suppressed", value: suppressed }, { key: "unknown", value: unknown }, { key: "old", value: old }, { key: "unchecked", value: unchecked }]} />
        <p className="text-xs text-slate-500">{MAILBOX_NOTE}</p>
      </div>

      {/* ---------------- running jobs ---------------- */}
      {jobs.length > 0 && !online && <OfflineNote />}
      {jobs.map((j) => (
        <div key={j.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-blue-100 bg-blue-50/50 px-3 py-2 text-sm">
          <JobPill s={j.status} />
          <span className="min-w-0 flex-1 truncate font-medium text-slate-800">{j.label}</span>
          <span className="text-xs text-slate-500">{j.step || "waiting"}</span>
          <div className="w-40"><Bar value={j.domains_total && j.pairs_done === 0 ? j.domains_done : j.pairs_done} total={(j.domains_total && j.pairs_done === 0 ? j.domains_total : j.pairs_total) || 1} /></div>
          <form action={stopVerifyJob}>
            <input type="hidden" name="id" value={j.id} />
            <input type="hidden" name="back" value={back} />
            <button className="text-xs font-semibold text-rose-600 hover:underline" disabled={j.stop_requested}>{j.status === "queued" ? "Cancel" : j.stop_requested ? "Stopping…" : "Stop"}</button>
          </form>
        </div>
      ))}

      <ValidateBar action={validateCompanies} total={all} unchecked={unchecked} query={query} back={back} label={scope || "All companies with email"} />

      {/* ---------------- companies ---------------- */}
      <div className={`${card} overflow-hidden`}>
        <div className="overflow-x-auto">
          <table className="w-full border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th className={`${th} w-10`}><SelectAll /></th>
                {["Company", "Email", "Status", "Score", "Match", "Why", "Checked"].map((h) => <th key={h} className={th}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={8} className="px-4 py-12 text-center text-slate-500">No company with an email matches these filters.</td></tr>}
              {rows.map((r) => {
                const eb = r.eb && r.eb.status !== "none" ? r.eb : null;
                const others = (eb?.emails ?? new Set([r.email, ...(r.emails ?? [])].filter(Boolean)).size) - 1;
                return (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <td className={td}><RowCheck id={r.id} label={r.name || "company"} /></td>
                    <td className={`${td} max-w-[260px]`}>
                      <Link href={`/companies/${r.id}`} className="block truncate font-medium text-slate-900 hover:text-indigo-700" title={r.name}>{r.name || "(no name)"}</Link>
                      <div className="truncate text-xs text-slate-500">{r.domain || "no website"}</div>
                    </td>
                    <td className={`${td} max-w-[260px]`}>
                      <div className="truncate text-slate-800" title={eb?.email ?? r.email ?? ""}>{eb?.email ?? r.email ?? (r.emails ?? [])[0] ?? "—"}</div>
                      {others > 0 && <div className="text-xs text-slate-400">+{others} more</div>}
                    </td>
                    <td className={td}>{eb ? <StatusBadge s={eb.status} tested={mailboxTested(scoreOf.get(r.id)?.reasons)} /> : <span className="text-xs text-slate-400">not checked</span>}</td>
                    <td className={`${td} tabular-nums text-slate-800`}>{eb ? <ScoreCell score={eb.score} reasons={scoreOf.get(r.id)?.reasons} status={eb.status} /> : ""}</td>
                    <td className={td}>{eb ? <MatchCell match={eb.business_match} score={eb.match_score} reasons={scoreOf.get(r.id)?.reasons} rel={scoreOf.get(r.id)?.rel} /> : ""}</td>
                    <td className={`${td} max-w-[260px]`}><ReasonChip code={reasons.get(r.id) ?? ""} /></td>
                    <td className={`${td} whitespace-nowrap text-xs text-slate-500`}>{eb ? when(eb.checked_at) : ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2 text-xs text-slate-500">
          <span>{n(total)} companies · page {page} of {Math.max(1, Math.ceil(total / PAGE))}</span>
          <Pager page={page} pages={Math.max(1, Math.ceil(total / PAGE))} href={(p) => dbHref(f, { page: p })} />
        </div>
      </div>
    </div>
  );
}
