import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import EngineBadge from "@/components/admin/EngineBadge";

export const dynamic = "force-dynamic";

// Colours (dataviz reference palette, slots 1-3, validated as a set: CVD ΔE 12.6, normal-vision ΔE 28.1).
// Each source keeps one colour everywhere; names + numbers always sit next to the colour (contrast relief).
const SRC = [
  { key: "google", label: "Google only", color: "#00b894" },
  { key: "both", label: "Google + Overture", color: "#f47230" },
  { key: "overture", label: "Overture only", color: "#257de0" },
] as const;
const BAR = "#257de0";        // single-hue magnitude bars
const TRACK = "#e6eefa";      // meter track (same ramp, light step)
const LIMIT_MB = 400;

type Dash = {
  companies: number; by_source: Record<string, number>; merged_away: number; with_email: number; with_phone: number;
  with_website: number; with_social: number; with_people: number; people: number; people_with_email: number; new_7d: number;
  by_state: { country: string; state: string; companies: number; google: number; overture: number; both: number; with_email: number; people: number }[];
  top_keywords: { keyword_id: number; keyword: string; google_rows: number; overture_rows: number; google_done: number; google_covered: number }[];
  locations: number; overture_done: number; google_searched: number; google_covered: number;
};
type Job = { id: number; type: string; status: string; keyword_text: string; locations_total: number; locations_done: number; rows_loaded: number; created_at: string };

const n = (x: number | null | undefined) => (x ?? 0).toLocaleString();
const pct = (a: number, b: number) => (b ? Math.round((a / b) * 1000) / 10 : 0);

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-3xl font-semibold tracking-tight text-slate-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

function Card({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
        <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{title}</h2>{right}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

/** Thin segmented bar: 2px surface gaps between parts, rounded ends, a native tooltip per part. */
function Segments({ parts, height = "h-2.5" }: { parts: { label: string; value: number; color: string }[]; height?: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0) || 1;
  return (
    <div className={`flex w-full gap-[2px] overflow-hidden rounded ${height}`} role="img"
         aria-label={parts.map((p) => `${p.label} ${p.value}`).join(", ")}>
      {parts.filter((p) => p.value > 0).map((p) => (
        <div key={p.label} title={`${p.label}: ${p.value.toLocaleString()} (${pct(p.value, total)}%)`}
             style={{ width: `${(p.value / total) * 100}%`, background: p.color, minWidth: 3 }} className="h-full first:rounded-l last:rounded-r" />
      ))}
    </div>
  );
}

/** Meter: a share of a whole, one hue on a same-ramp track. */
function Meter({ value, max, color = BAR, title }: { value: number; max: number; color?: string; title?: string }) {
  const w = Math.min(100, max ? (value / max) * 100 : 0);
  return (
    <div className="h-2 w-full rounded" style={{ background: TRACK }} title={title}>
      <div className="h-2 rounded" style={{ width: `${w}%`, background: color, minWidth: value > 0 ? 3 : 0 }} />
    </div>
  );
}

export default async function Dashboard() {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env and login
  const admin = await isAdmin(supabase);
  const [dashRes, sizeRes, jobsRes] = await Promise.all([
    supabase.rpc("app_dashboard"),
    admin ? supabase.rpc("engine_db_size_mb") : Promise.resolve({ data: null, error: null }),
    admin ? supabase.from("jobs").select("id, type, status, keyword_text, locations_total, locations_done, rows_loaded, created_at")
                    .order("id", { ascending: false }).limit(6)
          : Promise.resolve({ data: null, error: null }),
  ]);
  if (dashRes.error) return <p className="rounded-lg bg-red-50 p-4 text-sm text-red-700">Could not read the dashboard: {dashRes.error.message}</p>;
  const d = dashRes.data as Dash;
  const size = sizeRes.data == null ? null : Number(sizeRes.data);
  const jobs = (jobsRes.data ?? []) as Job[];
  const src = SRC.map((s) => ({ ...s, value: d.by_source?.[s.key] ?? 0 }));
  const maxState = Math.max(1, ...d.by_state.map((s) => s.companies));
  const contact = [
    { label: "Email", v: d.with_email, href: "/companies?f=1&email=1&bl=0" },
    { label: "Phone", v: d.with_phone, href: "/companies?f=1&phone=1&bl=0" },
    { label: "Website", v: d.with_website, href: "/companies?f=1&website=1&bl=0" },
    { label: "Social profile", v: d.with_social, href: "/companies?f=1&social=1&bl=0" },
    { label: "People", v: d.with_people, href: "/companies?f=1&people=1&bl=0" },
  ];

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Dashboard</h1>
          <p className="text-sm text-slate-500">Everything in the database right now (merged rows counted once).</p>
        </div>
        {admin && <EngineBadge supabase={supabase} />}
      </header>

      {/* KPI row */}
      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile label="Companies" value={n(d.companies)} sub={`${n(d.merged_away)} duplicates merged away`} />
        <Tile label="People" value={n(d.people)} sub={`at ${n(d.with_people)} companies`} />
        <Tile label="With email" value={`${pct(d.with_email, d.companies)}%`} sub={`${n(d.with_email)} companies`} />
        <Tile label="With website" value={`${pct(d.with_website, d.companies)}%`} sub={`${n(d.with_website)} companies`} />
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Companies by source">
          <Segments parts={src} height="h-3" />
          <ul className="mt-3 space-y-1.5 text-sm">
            {src.map((s) => (
              <li key={s.key} className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} aria-hidden="true" />
                <Link href={`/companies?f=1&bl=0&source=${s.key}`} className="text-slate-700 hover:text-indigo-700">{s.label}</Link>
                <span className="ml-auto tabular-nums text-slate-900">{n(s.value)}</span>
                <span className="w-14 text-right tabular-nums text-xs text-slate-500">{pct(s.value, d.companies)}%</span>
              </li>
            ))}
          </ul>
        </Card>

        <Card title="Contact coverage">
          <ul className="space-y-2.5 text-sm">
            {contact.map((c) => (
              <li key={c.label}>
                <div className="mb-1 flex items-baseline">
                  <Link href={c.href} className="text-slate-700 hover:text-indigo-700">{c.label}</Link>
                  <span className="ml-auto tabular-nums text-slate-900">{n(c.v)}</span>
                  <span className="w-14 text-right tabular-nums text-xs text-slate-500">{pct(c.v, d.companies)}%</span>
                </div>
                <Meter value={c.v} max={d.companies} title={`${c.label}: ${n(c.v)} of ${n(d.companies)}`} />
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Card title="By state / region" right={
          <span className="flex items-center gap-3 text-[11px] text-slate-500">
            {SRC.map((s) => <span key={s.key} className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm" style={{ background: s.color }} />{s.label}</span>)}
          </span>
        }>
          <table className="w-full text-sm">
            <thead className="text-left text-[11px] uppercase tracking-wide text-slate-400">
              <tr><th className="pb-2">State</th><th className="pb-2">Companies</th><th className="pb-2 text-right">Count</th><th className="pb-2 text-right">Email</th><th className="pb-2 text-right">People</th></tr>
            </thead>
            <tbody>
              {d.by_state.map((s) => (
                <tr key={s.country + s.state} className="border-t border-slate-100">
                  <td className="whitespace-nowrap py-2 pr-3">
                    <Link href={`/companies?f=1&bl=0&country=${s.country}&state=${encodeURIComponent(s.state)}`} className="text-slate-700 hover:text-indigo-700">
                      {s.state} <span className="text-xs text-slate-400">{s.country}</span>
                    </Link>
                  </td>
                  <td className="w-full py-2 pr-3">
                    <div style={{ width: `${Math.max(2, (s.companies / maxState) * 100)}%` }}>
                      <Segments parts={SRC.map((x) => ({ label: x.label, value: s[x.key], color: x.color }))} />
                    </div>
                  </td>
                  <td className="py-2 text-right tabular-nums text-slate-900">{n(s.companies)}</td>
                  <td className="py-2 pl-3 text-right tabular-nums text-slate-600">{pct(s.with_email, s.companies)}%</td>
                  <td className="py-2 pl-3 text-right tabular-nums text-slate-600">{n(s.people)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>

        <div className="space-y-4">
          <Card title="Coverage">
            <ul className="space-y-2.5 text-sm">
              {[
                { label: "Overture loaded (all categories)", v: d.overture_done },
                { label: "Google searched (any keyword)", v: d.google_searched },
                { label: "Google covered by a nearby search", v: d.google_covered },
              ].map((c) => (
                <li key={c.label}>
                  <div className="mb-1 flex items-baseline">
                    <span className="text-slate-700">{c.label}</span>
                    <span className="ml-auto tabular-nums text-slate-900">{n(c.v)}</span>
                    <span className="w-24 text-right text-xs text-slate-500">of {n(d.locations)}</span>
                  </div>
                  <Meter value={c.v} max={d.locations} />
                </li>
              ))}
            </ul>
          </Card>

          <Card title="Top keywords" right={admin ? <Link href="/admin/keywords" className="text-xs text-indigo-600 hover:underline">All keywords</Link> : null}>
            {!d.top_keywords.length ? <p className="text-sm text-slate-400">No keyword has data yet.</p> : (
              <table className="w-full text-sm">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-400">
                  <tr><th className="pb-1">Keyword</th><th className="pb-1 text-right">Google</th><th className="pb-1 text-right">Overture</th><th className="pb-1 text-right">Searched</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {d.top_keywords.map((k) => (
                    <tr key={k.keyword_id}>
                      <td className="py-1.5"><Link href={`/companies?f=1&bl=0&kw=${k.keyword_id}`} className="text-indigo-700 hover:underline">{k.keyword}</Link></td>
                      <td className="py-1.5 text-right tabular-nums">{n(k.google_rows)}</td>
                      <td className="py-1.5 text-right tabular-nums">{n(k.overture_rows)}</td>
                      <td className="py-1.5 text-right tabular-nums text-slate-500">{n(k.google_done)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
      </div>

      {admin && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
          <Card title="Database size">
            {size == null ? <p className="text-sm text-red-700">Could not read the size{sizeRes.error ? `: ${sizeRes.error.message}` : ""}.</p> : (
              <>
                <div className="flex items-baseline gap-2">
                  <span className="text-3xl font-semibold tracking-tight">{size.toFixed(1)} MB</span>
                  <span className="text-sm text-slate-500">of the {LIMIT_MB} MB limit ({pct(size, LIMIT_MB)}%)</span>
                </div>
                <div className="mt-2"><Meter value={size} max={LIMIT_MB} title={`${size} MB of ${LIMIT_MB} MB`} /></div>
                <p className="mt-2 text-xs text-slate-500">Loads that would go above {LIMIT_MB} MB are refused by the engine.</p>
              </>
            )}
          </Card>
          <Card title="Last jobs" right={<Link href="/admin/jobs" className="text-xs text-indigo-600 hover:underline">All jobs</Link>}>
            {!jobs.length ? <p className="text-sm text-slate-400">No job yet.</p> : (
              <table className="w-full text-sm">
                <tbody className="divide-y divide-slate-100">
                  {jobs.map((j) => (
                    <tr key={j.id}>
                      <td className="py-1.5 text-slate-500">#{j.id}</td>
                      <td className="py-1.5">{j.type}{j.keyword_text ? <span className="text-slate-500"> · {j.keyword_text}</span> : ""}</td>
                      <td className="py-1.5 tabular-nums text-slate-600">{j.locations_done}/{j.locations_total} locations</td>
                      <td className="py-1.5"><span className="rounded bg-slate-100 px-1.5 text-xs">{j.status}</span></td>
                      <td className="py-1.5 text-right text-xs text-slate-400">{new Date(j.created_at).toLocaleDateString("en-AU", { day: "numeric", month: "short" })}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
