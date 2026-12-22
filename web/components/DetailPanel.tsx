import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import { safeUrl } from "@/lib/filters";

type Row = Record<string, unknown>;

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.length ? v.join(" | ") : "—";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function Ext({ href, children }: { href: string | null; children: React.ReactNode }) {
  return href ? (
    <a href={href} target="_blank" rel="noopener noreferrer" className="break-all text-blue-700 underline">
      {children}
    </a>
  ) : (
    <span className="break-all">{children}</span>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mt-5">
      <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      {children}
    </section>
  );
}

// Side panel with everything known about one business (read as the logged-in user, through RLS).
export default async function DetailPanel({ supabase, id, closeHref }: {
  supabase: SupabaseClient; id: number; closeHref: string;
}) {
  const { data: b, error } = await supabase
    .from("businesses")
    .select("*, final_categories(final_id, name, origin, is_business_like)")
    .eq("id", id)
    .maybeSingle();

  let body: React.ReactNode;
  if (error) {
    body = <p className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read this business: {error.message}</p>;
  } else if (!b) {
    body = <p className="text-sm text-slate-500">This business was not found (or you may not see it).</p>;
  } else {
    const row = b as Row;
    const wid = row.website_id as number | null;
    const socialFilter = wid ? `business_id.eq.${id},website_id.eq.${wid}` : `business_id.eq.${id}`;
    const [socials, people, sources] = await Promise.all([
      supabase.from("social_profiles").select("platform, kind, handle, url, source, source_url, found_at")
        .or(socialFilter).order("platform"),
      supabase.from("people").select("name, role, role_text, email, email_label, evidence_url, source, confidence, linkedin_url, found_at")
        .eq("business_id", id).order("name"),
      supabase.from("field_sources").select("field, value, source, source_id, note, is_current, collected_at")
        .eq("business_id", id).order("field").order("source"),
    ]);
    const cat = row.final_categories as Row | null;
    const fields = Object.entries(row).filter(([k]) => k !== "geog" && k !== "final_categories");

    body = (
      <>
        <h2 className="text-lg font-semibold">{show(row.name)}</h2>
        <p className="text-sm text-slate-500">
          {cat ? `${show(cat.name)} (${show(cat.final_id)}, ${show(cat.origin)})` : "no final category"} ·
          source <b>{show(row.source)}</b> · {show(row.suburb)} {show(row.state)}
        </p>

        <Section title="All fields">
          <table className="w-full text-sm">
            <tbody>
              {fields.map(([k, v]) => (
                <tr key={k} className="border-b border-slate-100 align-top">
                  <td className="w-44 py-1 pr-2 text-slate-500">{k}</td>
                  <td className={`py-1 break-all ${show(v) === "—" ? "text-slate-300" : ""}`}>
                    {k === "website_url" || k === "maps_url" ? <Ext href={safeUrl(v as string)}>{show(v)}</Ext> : show(v)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section title={`Where each value came from (field_sources: ${sources.data?.length ?? 0})`}>
          {sources.error ? <p className="text-sm text-red-700">{sources.error.message}</p> :
            !sources.data?.length ? <p className="text-sm text-slate-500">No source rows.</p> : (
              <table className="w-full text-sm">
                <thead className="text-left text-slate-500">
                  <tr><th className="pr-2">field</th><th className="pr-2">value</th><th className="pr-2">source</th><th>note</th></tr>
                </thead>
                <tbody>
                  {sources.data.map((s, i) => (
                    <tr key={i} className="border-b border-slate-100 align-top">
                      <td className="py-1 pr-2">{s.field}{s.is_current ? " ✓" : ""}</td>
                      <td className="py-1 pr-2 break-all">{s.field === "website" ? <Ext href={safeUrl(s.value)}>{s.value}</Ext> : s.value}</td>
                      <td className="py-1 pr-2">{s.source}</td>
                      <td className="py-1 text-slate-500">{show(s.note)}<br /><span className="text-xs">{show(s.collected_at)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          <p className="mt-1 text-xs text-slate-400">✓ = the value shown on the business</p>
        </Section>

        <Section title={`Social profiles (${socials.data?.length ?? 0})`}>
          {socials.error ? <p className="text-sm text-red-700">{socials.error.message}</p> :
            !socials.data?.length ? <p className="text-sm text-slate-500">None.</p> : (
              <ul className="space-y-1 text-sm">
                {socials.data.map((s, i) => (
                  <li key={i}>
                    <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs">{s.platform}{s.kind !== "page" ? ` · ${s.kind}` : ""}</span>
                    <Ext href={safeUrl(s.url)}>{s.url}</Ext>
                    <span className="ml-2 text-xs text-slate-400">({s.source})</span>
                  </li>
                ))}
              </ul>
            )}
          <p className="mt-1 text-xs text-slate-400">Links only; LinkedIn and other profiles are never fetched by this project.</p>
        </Section>

        <Section title={`People (${people.data?.length ?? 0})`}>
          {people.error ? <p className="text-sm text-red-700">{people.error.message}</p> :
            !people.data?.length ? <p className="text-sm text-slate-500">No people yet.</p> : (
              <ul className="space-y-2 text-sm">
                {people.data.map((p, i) => (
                  <li key={i} className="rounded border border-slate-200 p-2">
                    <b>{p.name}</b> · {p.role}{p.role_text ? <span className="text-slate-500"> (“{p.role_text}”)</span> : null}
                    {p.email && (
                      <div>
                        {p.email}{" "}
                        <span className={`rounded px-1.5 py-0.5 text-xs ${p.email_label === "published" ? "bg-green-100 text-green-800" : "bg-amber-100 text-amber-800"}`}>
                          {p.email_label}
                        </span>
                      </div>
                    )}
                    <div className="text-xs text-slate-500">
                      source {p.source} · confidence {p.confidence}
                      {safeUrl(p.evidence_url) && <> · <Ext href={safeUrl(p.evidence_url)}>evidence</Ext></>}
                      {safeUrl(p.linkedin_url) && <> · <Ext href={safeUrl(p.linkedin_url)}>LinkedIn (link only)</Ext></>}
                    </div>
                  </li>
                ))}
              </ul>
            )}
        </Section>
      </>
    );
  }

  return (
    <aside className="fixed inset-y-0 right-0 z-30 w-full max-w-xl overflow-y-auto border-l border-slate-200 bg-white p-5 shadow-2xl">
      <div className="mb-3 flex justify-end">
        <Link href={closeHref} scroll={false} className="rounded border border-slate-300 px-2 py-1 text-sm">Close ✕</Link>
      </div>
      {body}
    </aside>
  );
}
