import Link from "next/link";
import { notFound } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { safeUrl } from "@/lib/companies";
import { SENIORITY, SENIORITY_STYLE } from "@/lib/people";
import {
  MAILBOX_UNTESTED, MAILBOX_UNTESTED_HELP, MATCH_HELP, MATCH_STYLE, MATCH_TEXT, PROVISIONAL, PROVISIONAL_HELP, STATUS_ICON, STATUS_STYLE,
  STATUS_TEXT, mailboxTested, mainReason, reasonText,
} from "@/lib/emailCheck";
import { Avatar, SocialIcons, SourceBadge, Stars } from "@/components/companies/Bits";

export const dynamic = "force-dynamic";

type Row = Record<string, unknown>;
const txt = (v: unknown) => (v === null || v === undefined || v === "" ? "" : String(v));
const date = (v: unknown) => (v ? new Date(String(v)).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : "");

function Card({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-slate-100 px-4 py-2.5">
        <h2 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{title}</h2>
        {right}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  const empty = children === "" || children === null || children === undefined;
  return (
    <div className="grid grid-cols-[8.5rem_1fr] gap-2 py-1 text-sm">
      <dt className="text-slate-500">{label}</dt>
      <dd className={`min-w-0 break-words ${empty ? "text-slate-300" : "text-slate-800"}`}>{empty ? "—" : children}</dd>
    </div>
  );
}

function Ext({ href, children }: { href: string | null; children: React.ReactNode }) {
  return href ? <a href={href} target="_blank" rel="noopener noreferrer" className="break-all text-indigo-600 hover:underline">{children}</a>
              : <span className="break-all">{children}</span>;
}

export default async function CompanyProfile({ params }: { params: Promise<{ id: string }> }) {
  const { id: raw } = await params;
  const id = Number(raw);
  if (!Number.isInteger(id) || id <= 0) notFound();
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env and login

  const { data: b, error } = await supabase.from("businesses")
    .select("*, category_items(id, name, group_id, category_groups(id, name)), " +
            "locations(id, city, state, postcode, country), websites(website_status, website_http_status, website_checked_at, website_final_url, " +
            "email_checking_status, email_find_at, email_source_url, apollo_status)")
    .eq("id", id).maybeSingle();
  if (error) return <p className="rounded-lg bg-red-50 p-4 text-sm text-red-700">Could not read this company: {error.message}</p>;
  if (!b) notFound();
  const r = b as unknown as Row;
  const wid = r.website_id as number | null;

  const [socials, people, kws, sources, merges, checks] = await Promise.all([
    supabase.from("social_profiles").select("platform, kind, handle, url, source, source_url, found_at, seen_at")
      .or(wid ? `business_id.eq.${id},website_id.eq.${wid}` : `business_id.eq.${id}`).order("platform"),
    supabase.from("people").select("id, name, role, role_text, email, email_label, evidence_url, source, confidence, linkedin_url, found_at, last_seen_at, prefix, first_name, last_name, title, seniority, is_person, not_person_reason, duplicate_of")
      .eq("business_id", id).order("name"),
    supabase.from("business_keywords").select("keyword_id, match_via, distance_km, position, found_at, is_current, keywords(text)")
      .eq("business_id", id).order("found_at", { ascending: false }),
    supabase.from("field_sources").select("field, value, source, note, is_current, collected_at")
      .eq("business_id", id).order("field").order("collected_at", { ascending: false }),
    supabase.from("business_merges").select("id, survivor_id, merged_id, method, score, distance_m, status, note, created_at")
      .or(`survivor_id.eq.${id},merged_id.eq.${id}`).order("created_at", { ascending: false }),
    // email check results (engine/email_validate.py); no rows / no table yet = nothing shown
    supabase.from("email_checks").select("raw_key, status, score, reasons, suggestion, shared_with, checked_at, business_match, match_score")
      .eq("business_id", id).eq("is_current", true),
  ]);
  // real people first, most senior first; headings the crawler mistook for names are listed apart
  const rank = (x: string) => { const k = Object.keys(SENIORITY).indexOf(x); return k < 0 ? 99 : k; };
  const realPeople = (people.data ?? []).filter((p) => p.is_person && !p.duplicate_of).sort((a, b) => rank(a.seniority) - rank(b.seniority));
  // the same person found again with another spelling / on another page (people_dedupe.py): listed under the main row
  const copiesOf = (id: number) => (people.data ?? []).filter((p) => p.duplicate_of === id);
  const notPeople = (people.data ?? []).filter((p) => !p.is_person);

  // merged away? show where it went
  const mergedInto = r.merged_into_id as number | null;
  // YOUR category list: Business Category › Subcategory (businesses.category_item_id)
  const cat = r.category_items as { id: string; name: string; category_groups: { id: string; name: string } | null } | null;
  const loc = r.locations as Row | null;
  const web = r.websites as Row | null;
  const site = safeUrl(r.website_url as string);
  const phones = [...new Set([txt(r.phone), ...((r.other_phones as string[] | null) ?? [])].filter(Boolean))];
  const emails = [...new Set([txt(r.email), ...((r.emails as string[] | null) ?? [])].filter(Boolean))];
  const lat = r.latitude as number | null, lng = r.longitude as number | null;
  const maps = safeUrl(r.maps_url as string) ?? (lat != null && lng != null ? `https://www.google.com/maps?q=${lat},${lng}` : null);
  // where each email was found (field_sources note), so the evidence page can be shown next to it
  const emailSrc = new Map<string, string>();
  for (const s of sources.data ?? []) if (s.field === "email" && s.note && !emailSrc.has(s.value)) emailSrc.set(s.value, s.note);
  const conflicts = (sources.data ?? []).filter((s) => /conflict/i.test(s.note ?? ""));
  type EC = {
    raw_key: string; status: string; score: number; reasons: string[]; suggestion: string; shared_with: number; checked_at: string;
    business_match: string; match_score: number;     // rules v6: does the email fit this company ('' = invalid / do not contact)
  };
  const checkOf = new Map<string, EC>();   // same key as the engine: spaces trimmed, lower case
  for (const c of (checks.error ? [] : checks.data ?? []) as EC[]) checkOf.set(c.raw_key, c);
  const emailKey = (e: string) => e.replace(/^ +| +$/g, "").toLowerCase();

  return (
    <div className="space-y-4">
      <div className="text-sm"><Link href="/companies" className="text-indigo-600 hover:underline">‹ Companies</Link></div>

      {mergedInto && (
        <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          This row was merged into <Link href={`/companies/${mergedInto}`} className="font-medium underline">company #{mergedInto}</Link>.
        </div>
      )}

      {/* ---------------- header ---------------- */}
      <header className="flex flex-wrap items-start gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <Avatar name={txt(r.name) || "?"} size="h-14 w-14 text-xl" />
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{txt(r.name) || "(no name)"}</h1>
          <p className="mt-0.5 text-sm text-slate-500">
            {cat ? <>
              {cat.category_groups && <><Link href={`/companies?f=1&bl=0&grp=${cat.category_groups.id}`} className="hover:text-indigo-700 hover:underline">{cat.category_groups.name}</Link> <span className="text-slate-400">›</span> </>}
              <Link href={`/companies?f=1&bl=0&grp=${cat.category_groups?.id ?? ""}&cat=${cat.id}`} className="font-medium text-slate-700 hover:text-indigo-700 hover:underline">{cat.name}</Link>
              <span className="text-slate-400"> · {cat.id}</span>
            </> : txt(r.google_category) || "no category"}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
            <SourceBadge source={txt(r.source)} />
            {txt(r.business_status) && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">{txt(r.business_status)}</span>}
            {txt(r.org_type) && <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] text-amber-800 ring-1 ring-amber-200">{txt(r.org_type)}{r.org_type_confidence ? ` · ${txt(r.org_type_confidence)}` : ""}</span>}
            <Stars rating={r.rating as number | null} count={r.review_count as number | null} />
            <SocialIcons links={(socials.data ?? []) as { platform: string; url: string }[]} />
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {site && <a href={site} target="_blank" rel="noopener noreferrer" className="rounded-md border border-slate-200 px-3 py-1.5 text-sm shadow-sm hover:bg-slate-50">Website ↗</a>}
          {maps && <a href={maps} target="_blank" rel="noopener noreferrer" className="rounded-md border border-slate-200 px-3 py-1.5 text-sm shadow-sm hover:bg-slate-50">Map ↗</a>}
        </div>
      </header>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)]">
        {/* ---------------- left column ---------------- */}
        <div className="space-y-4">
          <Card title="Contact">
            <dl>
              <Field label={phones.length > 1 ? "Phones" : "Phone"}>{phones.length ? phones.map((p) => <div key={p}>{p}</div>) : ""}</Field>
              <Field label={emails.length > 1 ? `Emails (${emails.length})` : "Email"}>
                {emails.length ? emails.map((e) => (
                  <div key={e} className="flex flex-wrap items-baseline gap-x-2">
                    <a href={`mailto:${e}`} className="text-indigo-600 hover:underline">{e}</a>
                    {emailSrc.get(e) && <span className="text-xs text-slate-400">{emailSrc.get(e)}</span>}
                    {(() => {
                      const c = checkOf.get(emailKey(e));
                      if (!c) return null;
                      const main = mainReason(c.reasons, c.status);
                      return (
                        <div className="w-full text-xs" title={`${c.reasons.map(reasonText).join("\n")}\nchecked ${date(c.checked_at)}`}>
                          <span className={`mr-1 inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 font-semibold ring-1 ring-inset ${STATUS_STYLE[c.status] ?? STATUS_STYLE.unknown}`}>
                            <span aria-hidden="true">{STATUS_ICON[c.status] ?? "?"}</span>{STATUS_TEXT[c.status] ?? c.status} · {c.score}
                          </span>
                          {c.business_match && (
                            <span className={`mr-1 inline-flex items-center rounded-full px-1.5 py-0.5 font-medium ring-1 ring-inset ${MATCH_STYLE[c.business_match] ?? MATCH_STYLE.medium}`}
                                  title={`${MATCH_HELP[c.business_match] ?? ""} (not part of the score)`}>
                              {MATCH_TEXT[c.business_match] ?? c.business_match} · {c.match_score}
                            </span>
                          )}
                          {c.status === "unknown" && <span className="mr-1 text-[10px] font-medium uppercase tracking-wide text-slate-400" title={PROVISIONAL_HELP}>{PROVISIONAL} score</span>}
                          {(c.status === "likely_good" || c.status === "valid") && !mailboxTested(c.reasons) &&
                            <span className="mr-1 text-slate-500" title={MAILBOX_UNTESTED_HELP}>{MAILBOX_UNTESTED} ·</span>}
                          <span className="text-slate-500">{main ? reasonText(main) : ""}</span>
                          {c.suggestion && <span className="ml-1 text-amber-700">typo? maybe {c.suggestion}</span>}
                        </div>
                      );
                    })()}
                  </div>
                )) : ""}
              </Field>
              <Field label="Website">{site ? <Ext href={site}>{site.replace(/^https?:\/\//, "")}</Ext> : ""}</Field>
              <Field label="Domain">{txt(r.domain)}</Field>
              <Field label="Social">
                {socials.data?.length ? socials.data.map((s, i) => (
                  <div key={i} className="mb-1">
                    <span className="mr-1 rounded bg-slate-100 px-1 text-[11px] font-semibold text-slate-600">{s.platform}</span>
                    <Ext href={safeUrl(s.url)}>{s.handle || s.url.replace(/^https?:\/\/(www\.)?/, "")}</Ext>
                    <div className="text-[11px] text-slate-400">
                      {safeUrl(s.source_url) ? <>found on <Ext href={safeUrl(s.source_url)}>{String(s.source_url).replace(/^https?:\/\/(www\.)?/, "").slice(0, 50)}</Ext></> : `from ${s.source}`}
                      {s.found_at ? ` · ${date(s.found_at)}` : ""}{s.seen_at && s.seen_at !== s.found_at ? ` · seen ${date(s.seen_at)}` : ""}
                    </div>
                  </div>
                )) : ""}
              </Field>
              <Field label="ABN">{txt(r.abn)}</Field>
            </dl>
            <p className="mt-2 text-[11px] text-slate-400">Emails are only ones written on a page (never guessed). Social links are links only; LinkedIn is never fetched.</p>
          </Card>

          <Card title="Location">
            <dl>
              <Field label="Address">{txt(r.address)}</Field>
              <Field label="Suburb">{[txt(r.suburb), txt(r.state), txt(r.postcode)].filter(Boolean).join(" ")}</Field>
              <Field label="Country">{txt(r.country)}</Field>
              <Field label="Linked location">{loc ? `${txt(loc.city)} ${txt(loc.postcode)}, ${txt(loc.state)}` : ""}</Field>
              <Field label="Coordinates">{lat != null && lng != null ? <Ext href={maps}>{lat.toFixed(5)}, {lng.toFixed(5)}</Ext> : ""}</Field>
              <Field label="Plus code">{txt(r.plus_code)}</Field>
            </dl>
          </Card>

          <Card title="Google listing">
            <dl>
              <Field label="Google business tag">{txt(r.google_category)}</Field>
              <Field label="Rating">{r.rating != null ? <Stars rating={r.rating as number} count={r.review_count as number | null} /> : ""}</Field>
              <Field label="Price level">{txt(r.price_level)}</Field>
              <Field label="Hours">{txt(r.hours)}</Field>
              <Field label="About">{txt(r.about)}</Field>
              <Field label="Maps">{safeUrl(r.maps_url as string) ? <Ext href={safeUrl(r.maps_url as string)}>open in Google Maps</Ext> : ""}</Field>
              <Field label="Last seen">{date(r.last_seen_at)}</Field>
            </dl>
          </Card>

          <Card title="Enrichment">
            <dl>
              <Field label="Website visit">{txt(r.enrich_status).replace(/_/g, " ")}</Field>
              <Field label="Visited">{date(r.enriched_at)}</Field>
              <Field label="Website status">{web ? [txt(web.website_status), txt(web.website_http_status)].filter(Boolean).join(" · ") : ""}</Field>
              <Field label="Final URL">{web && safeUrl(web.website_final_url as string) ? <Ext href={safeUrl(web.website_final_url as string)}>{txt(web.website_final_url)}</Ext> : ""}</Field>
              <Field label="Website checked">{web ? date(web.website_checked_at) : ""}</Field>
              <Field label="Email search">{web ? [txt(web.email_checking_status), date(web.email_find_at)].filter(Boolean).join(" · ") : ""}</Field>
              <Field label="Emails found on">{web && safeUrl(web.email_source_url as string) ? <Ext href={safeUrl(web.email_source_url as string)}>{txt(web.email_source_url)}</Ext> : ""}</Field>
              <Field label="Apollo status">{web ? txt(web.apollo_status) : ""}</Field>
            </dl>
          </Card>

          <Card title="Record details">
            <dl>
              <Field label="Company ID">#{id}</Field>
              <Field label="Phone (intl)">{txt(r.phone_e164)}</Field>
              <Field label="Other websites">{((r.other_websites as string[] | null) ?? []).length ? ((r.other_websites as string[]).map((u) => <div key={u}><Ext href={safeUrl(u)}>{u}</Ext></div>)) : ""}</Field>
              <Field label="Category ID">{txt(r.category_item_id)}</Field>
              <Field label="Old category ID">{txt(r.final_category_id)}</Field>
              <Field label="Overture category">{txt(r.overture_category)}</Field>
              <Field label="Google place key">{r.google_place_key ? <span className="font-mono text-xs">{txt(r.google_place_key)}</span> : ""}</Field>
              <Field label="Overture ID">{r.overture_id ? <span className="font-mono text-xs">{txt(r.overture_id)}</span> : ""}</Field>
              <Field label="Org type">{txt(r.org_type) ? `${txt(r.org_type)}${r.org_type_confidence ? ` (${txt(r.org_type_confidence)})` : ""}` : ""}</Field>
              <Field label="Org type evidence">{txt(r.org_type_evidence)}</Field>
              <Field label="Listing details">{[txt(r.details_status), date(r.details_at)].filter(Boolean).join(" · ")}</Field>
              <Field label="First found">{date(r.first_found_at ?? r.created_at)}</Field>
              <Field label="Last seen">{date(r.last_seen_at)}</Field>
              <Field label="Updated">{date(r.updated_at)}</Field>
            </dl>
            <p className="mt-2 text-[11px] text-slate-400">
              Not collected yet (in the reference model, not in our data): founded year, logo, company LinkedIn ID,
              stock symbol, employee count.
            </p>
          </Card>
        </div>

        {/* ---------------- right column ---------------- */}
        <div className="space-y-4">
          <Card title={`People (${realPeople.length})`}>
            {people.error ? <p className="text-sm text-red-700">{people.error.message}</p> :
              !realPeople.length ? <p className="text-sm text-slate-400">No people found on this company’s website yet.</p> : (
                <ul className="divide-y divide-slate-100">
                  {realPeople.map((p) => (
                    <li key={p.id} className="flex gap-3 py-2.5 first:pt-0 last:pb-0">
                      <Avatar name={p.name} size="h-9 w-9 text-sm" />
                      <div className="min-w-0 flex-1 text-sm">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-slate-900">{p.name}</span>
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${SENIORITY_STYLE[p.seniority] ?? SENIORITY_STYLE.unknown}`}>
                            {SENIORITY[p.seniority as keyof typeof SENIORITY] ?? p.seniority}
                          </span>
                        </div>
                        <div className="text-slate-700">{p.title || p.role}</div>
                        {(p.first_name || p.last_name) && (
                          <div className="text-xs text-slate-500">
                            {p.prefix && <>Prefix <b className="font-medium text-slate-700">{p.prefix}</b> · </>}
                            First <b className="font-medium text-slate-700">{p.first_name || "—"}</b> · Last <b className="font-medium text-slate-700">{p.last_name || "—"}</b>
                          </div>
                        )}
                        {p.role_text && p.role_text !== p.title && <div className="line-clamp-2 text-xs text-slate-400">found as: “{p.role_text}”</div>}
                        {copiesOf(p.id).length > 0 && (
                          <div className="text-xs text-slate-500">also written as: {copiesOf(p.id).map((c, i) => (
                            <span key={c.id}>{i > 0 && ", "}{safeUrl(c.evidence_url) ? <Ext href={safeUrl(c.evidence_url)}>{c.name}</Ext> : c.name}</span>
                          ))}</div>
                        )}
                        {p.email && (
                          <div>
                            <a href={`mailto:${p.email}`} className="text-indigo-600 hover:underline">{p.email}</a>{" "}
                            <span className={`rounded px-1 text-[11px] ${p.email_label === "published" ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>{p.email_label}</span>
                          </div>
                        )}
                        <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-slate-400">
                          {safeUrl(p.evidence_url) && <Ext href={safeUrl(p.evidence_url)}>evidence page</Ext>}
                          {safeUrl(p.linkedin_url) && <Ext href={safeUrl(p.linkedin_url)}>LinkedIn (link only)</Ext>}
                          <span>{p.source} · confidence {p.confidence}</span>
                          {p.found_at && <span>found {date(p.found_at)}</span>}
                          {p.last_seen_at && p.last_seen_at !== p.found_at && <span>seen {date(p.last_seen_at)}</span>}
                        </div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
          </Card>

          {notPeople.length > 0 && (
            <details className="-mt-2 rounded-xl border border-amber-200 bg-amber-50/50 px-4 py-2 text-sm">
              <summary className="cursor-pointer text-amber-800">{notPeople.length} more {notPeople.length === 1 ? "entry" : "entries"} hidden: not a person</summary>
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {notPeople.map((p) => <li key={p.id}><b>{p.name}</b> · {p.not_person_reason}</li>)}
              </ul>
            </details>
          )}

          <Card title={`Found by (${kws.data?.length ?? 0})`}>
            {!kws.data?.length ? <p className="text-sm text-slate-400">Not linked to any keyword yet.</p> : (
              <table className="w-full text-sm">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-400">
                  <tr><th className="pb-1">Keyword</th><th className="pb-1">How</th><th className="pb-1 text-right">Distance</th><th className="pb-1 text-right">Position</th><th className="pb-1 text-right">Date</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {kws.data.map((k, i) => {
                    const kw = k.keywords as unknown as { text: string } | null;
                    return (
                      <tr key={i} className={k.is_current ? "" : "text-slate-300 line-through"}>
                        <td className="py-1.5"><Link href={`/companies?kw=${k.keyword_id}`} className="text-indigo-600 hover:underline">{kw?.text ?? `#${k.keyword_id}`}</Link></td>
                        <td className="py-1.5 text-slate-600">{k.match_via === "google_search" ? "Google search" : k.match_via === "overture_category" ? "Overture category" : "Overture name"}</td>
                        <td className="py-1.5 text-right">{k.distance_km != null ? `${Number(k.distance_km).toFixed(1)} km` : "—"}</td>
                        <td className="py-1.5 text-right">{k.position ?? "—"}</td>
                        <td className="py-1.5 text-right text-slate-500">{date(k.found_at)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </Card>

          <Card title="Data quality" right={conflicts.length ? <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] text-amber-800 ring-1 ring-amber-200">{conflicts.length} conflict(s)</span> : null}>
            <div className="space-y-3 text-sm">
              <div>
                <div className="mb-1 font-medium text-slate-700">Merges ({merges.data?.length ?? 0})</div>
                {!merges.data?.length ? <p className="text-slate-400">No merge.</p> : (
                  <ul className="space-y-1">
                    {merges.data.map((m) => {
                      const other = m.survivor_id === id ? m.merged_id : m.survivor_id;
                      return (
                        <li key={m.id} className="text-slate-600">
                          <span className="rounded bg-slate-100 px-1.5 text-xs">{m.status}</span>{" "}
                          {m.survivor_id === id ? "took in" : "merged into"} <Link href={`/companies/${other}`} className="text-indigo-600 hover:underline">#{other}</Link>
                          {" "}by {m.method}{m.distance_m != null ? `, ${Math.round(m.distance_m)} m apart` : ""}{m.score != null ? `, score ${Number(m.score).toFixed(2)}` : ""}
                          <span className="text-xs text-slate-400"> · {date(m.created_at)}</span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
              <details className="group">
                <summary className="cursor-pointer font-medium text-slate-700">Where each value came from ({sources.data?.length ?? 0})</summary>
                {!sources.data?.length ? <p className="mt-1 text-slate-400">No source rows.</p> : (
                  <table className="mt-2 w-full text-xs">
                    <thead className="text-left uppercase tracking-wide text-slate-400"><tr><th className="pb-1">Field</th><th className="pb-1">Value</th><th className="pb-1">Source</th><th className="pb-1">Note</th></tr></thead>
                    <tbody className="divide-y divide-slate-100">
                      {sources.data.map((s, i) => (
                        <tr key={i} className={`align-top ${/conflict/i.test(s.note ?? "") ? "bg-amber-50/60" : ""}`}>
                          <td className="py-1 pr-2">{s.field}{s.is_current ? " ✓" : ""}</td>
                          <td className="max-w-56 break-all py-1 pr-2">{s.value}</td>
                          <td className="py-1 pr-2">{s.source}</td>
                          <td className="py-1 text-slate-500">{s.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <p className="mt-1 text-[11px] text-slate-400">✓ = the value shown on the company. Yellow rows = a different value from another source.</p>
              </details>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
