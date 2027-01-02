import { safeUrl } from "@/lib/companies";
import { patternExample } from "@/lib/emailFinder";
import { SocialIcons, SourceBadge } from "@/components/companies/Bits";
import { MAILBOX_UNTESTED, MATCH_TEXT, OLD_STATUSES, PROVISIONAL, STATUS_ICON, STATUS_STYLE, STATUS_TEXT } from "@/lib/emailCheck";

/** the Email column's hover: email_best keeps no reasons, so an unverified (or old likely good) best email says
 *  "mailbox untested" here; the company page reads email_checks and shows every reason */
const statusNote = (s: string) =>
  s === "unverified" || OLD_STATUSES.includes(s) ? ` (${MAILBOX_UNTESTED})`
    : s === "unknown" ? ` (${PROVISIONAL}: no clear answer yet)` : "";
/** ... and how well it fits the company (rules v6: not part of the score) */
const matchNote = (m: string | null | undefined, pts: number | null | undefined) => (m ? ` · ${MATCH_TEXT[m] ?? m} ${pts ?? ""}` : "");

// Companies table columns. "Company" is always shown (and stays on the left when scrolling sideways);
// the others can be switched on / off with the Columns button (?cols=...). Fields follow the reference models
// (GmbScrapingData / Place / Organization) as far as our data has them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type R = Record<string, any>;

export type Col = { key: string; label: string; width: number; def: boolean; select?: string; cell: (r: R) => React.ReactNode; group: string };

const dash = <span className="text-slate-300">—</span>;
const t = (v: unknown) => (v === null || v === undefined || v === "" ? dash : String(v));
const date = (v: unknown) => (v ? new Date(String(v)).toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" }) : dash);
const trunc = (v: unknown, cls = "") => (v ? <div className={`truncate ${cls}`} title={String(v)}>{String(v)}</div> : dash);

export const COLUMNS: Col[] = [
  // ---- shown by default
  { key: "category", label: "Category", width: 200, def: true, group: "Business", // YOUR list: Subcategory, Business Category under it
    cell: (r) => r.category_items ? (
      <div className="min-w-0" title={`${r.category_items.category_groups?.name ?? ""} › ${r.category_items.name}`}>
        <div className="truncate font-medium text-slate-700">{r.category_items.name}</div>
        <div className="truncate text-[11px] text-slate-400">{r.category_items.category_groups?.name}</div>
      </div>) : dash },
  { key: "google_category", label: "Google business tag", width: 180, def: true, group: "Business", // what Google says
    cell: (r) => trunc(r.google_category, "text-slate-600") },
  { key: "location", label: "Location", width: 150, def: true, group: "Location", cell: (r) => <>
      {trunc(r.suburb, "text-slate-700")}
      <div className="text-xs font-medium text-slate-400">{[r.state, r.postcode, r.country].filter(Boolean).join(" · ")}</div>
    </> },
  { key: "phone", label: "Phone", width: 140, def: true, group: "Contact", cell: (r) => <>
      <div className="truncate font-semibold tabular-nums text-slate-800">{r.phone || <span className="font-normal text-slate-300">—</span>}</div>
      {(r.other_phones?.length ?? 0) > 0 && <div className="text-xs text-slate-400">+{r.other_phones.length} more</div>}
    </>, select: "other_phones" },
  { key: "email", label: "Email", width: 240, def: true, group: "Contact", select: "email_best(email, status, score, business_match, match_score)", cell: (r) => {
      const emails = [...new Set([r.email, ...(r.emails ?? [])].filter(Boolean))] as string[];
      const b = r.email_best && r.email_best.status !== "none" ? r.email_best : null;   // the email check's best email
      const shown = b?.email || emails[0];
      return emails.length ? <div className="flex min-w-0 items-center gap-1">
        {b && <span className={`shrink-0 rounded-full px-1.5 text-[11px] font-bold ring-1 ring-inset ${STATUS_STYLE[b.status] ?? STATUS_STYLE.unknown}`}
                    title={`${STATUS_TEXT[b.status] ?? b.status}: score ${b.score}${statusNote(b.status)}${matchNote(b.business_match, b.match_score)}`}>{STATUS_ICON[b.status] ?? "?"}</span>}
        <span className="truncate text-slate-700" title={emails.join(", ")}>{shown}</span>
        {emails.length > 1 && <span className="shrink-0 rounded bg-slate-100 px-1 text-xs font-semibold text-slate-500">+{emails.length - 1}</span>}
      </div> : dash;
    } },
  { key: "format", label: "Email format", width: 170, def: false, group: "Contact", // email_formats by domain (no DB column: page.tsx attaches _formats)
    cell: (r) => r._formats?.length ? (
      <div className="flex flex-wrap gap-1">
        {r._formats.map((fmt: { pattern: string; verified: boolean }) => (
          <span key={fmt.pattern} className="rounded bg-slate-50 px-1 text-[11px] ring-1 ring-inset ring-slate-200" title={`${fmt.pattern} — ${patternExample(fmt.pattern)}`}>
            <span className="font-mono text-slate-700">{fmt.pattern}</span>
            <span className={`ml-1 text-[10px] font-semibold ${fmt.verified ? "text-emerald-700" : "text-slate-500"}`}>{fmt.verified ? "✓" : "~"}</span>
          </span>
        ))}
      </div>) : dash },
  { key: "people", label: "People", width: 80, def: true, group: "Contact", cell: (r) => {
      const n = r.people?.[0]?.count ?? 0;
      return n ? <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-bold text-indigo-700">{n}</span> : dash;
    } },
  { key: "social", label: "Social", width: 120, def: true, group: "Contact", cell: (r) => <SocialIcons links={r.social_profiles ?? []} /> },
  { key: "rating", label: "Rating", width: 100, def: true, group: "Google listing", cell: (r) => r.rating != null ? <>
      <div className="font-semibold text-slate-800"><span className="text-amber-500">★</span> {Number(r.rating).toFixed(1)}</div>
      {r.review_count != null && <div className="text-xs text-slate-400">{Number(r.review_count).toLocaleString()} reviews</div>}
    </> : dash },
  { key: "source", label: "Source", width: 110, def: true, group: "Data", cell: (r) => <SourceBadge source={r.source} short /> },
  // ---- more columns (off by default)
  { key: "address", label: "Address", width: 260, def: false, group: "Location", select: "address", cell: (r) => trunc(r.address, "text-slate-700") },
  { key: "coords", label: "Map", width: 90, def: false, group: "Location", select: "latitude, longitude, maps_url", cell: (r) => {
      const u = safeUrl(r.maps_url) ?? (r.latitude != null ? `https://www.google.com/maps?q=${r.latitude},${r.longitude}` : null);
      return u ? <a href={u} target="_blank" rel="noopener noreferrer" className="relative z-10 text-indigo-600 hover:underline">open ↗</a> : dash;
    } },
  { key: "website", label: "Website", width: 220, def: false, group: "Contact", cell: (r) => {
      const u = safeUrl(r.website_url);
      return u ? <a href={u} target="_blank" rel="noopener noreferrer" className="relative z-10 block truncate text-indigo-600 hover:underline" title={u}>{u.replace(/^https?:\/\/(www\.)?/, "")}</a> : dash;
    } },
  { key: "e164", label: "Phone (intl)", width: 140, def: false, group: "Contact", select: "phone_e164", cell: (r) => t(r.phone_e164) },
  { key: "overture_category", label: "Overture category", width: 180, def: false, group: "Business", select: "overture_category", cell: (r) => trunc(r.overture_category) },
  { key: "category_id", label: "Category ID", width: 100, def: false, group: "Business", select: "category_item_id", cell: (r) => t(r.category_item_id) },
  { key: "old_category_id", label: "Old category ID", width: 120, def: false, group: "Business", select: "final_category_id", cell: (r) => t(r.final_category_id) },
  { key: "business_status", label: "Business status", width: 130, def: false, group: "Google listing", select: "business_status", cell: (r) => t(r.business_status) },
  { key: "hours", label: "Hours", width: 220, def: false, group: "Google listing", select: "hours", cell: (r) => trunc(r.hours, "text-xs") },
  { key: "price", label: "Price level", width: 100, def: false, group: "Google listing", select: "price_level", cell: (r) => t(r.price_level) },
  { key: "keywords", label: "Found by keyword", width: 200, def: false, group: "Data", select: "kwl:business_keywords(match_via, is_current, keywords(text))", cell: (r) => {
      const ks = ((r.kwl ?? []) as { is_current: boolean; keywords: { text: string } | null }[]).filter((k) => k.is_current).map((k) => k.keywords?.text).filter(Boolean);
      return ks.length ? trunc(ks.join(", "), "text-slate-700") : dash;
    } },
  { key: "enrich", label: "Website visit", width: 130, def: false, group: "Data", select: "enrich_status", cell: (r) => t(String(r.enrich_status ?? "").replace(/_/g, " ")) },
  { key: "org_type", label: "Org type", width: 110, def: false, group: "Business", select: "org_type, org_type_confidence", cell: (r) => r.org_type ? `${r.org_type}${r.org_type_confidence ? ` (${r.org_type_confidence})` : ""}` : dash },
  { key: "abn", label: "ABN", width: 120, def: false, group: "Business", select: "abn", cell: (r) => t(r.abn) },
  { key: "place_key", label: "Google place key", width: 200, def: false, group: "Data", select: "google_place_key", cell: (r) => trunc(r.google_place_key, "font-mono text-xs") },
  { key: "first_found", label: "First found", width: 120, def: false, group: "Data", select: "first_found_at, created_at", cell: (r) => date(r.first_found_at ?? r.created_at) },
  { key: "last_seen", label: "Last seen", width: 120, def: false, group: "Data", select: "last_seen_at", cell: (r) => date(r.last_seen_at) },
  { key: "updated", label: "Updated", width: 120, def: false, group: "Data", select: "updated_at", cell: (r) => date(r.updated_at) },
];

export const DEFAULT_COLS = COLUMNS.filter((c) => c.def).map((c) => c.key);

/** ?cols=a,b,c -> the chosen columns in table order (unknown keys ignored; empty -> the defaults). */
export function chosenColumns(raw: string | string[] | undefined): Col[] {
  const s = (Array.isArray(raw) ? raw.join(",") : raw ?? "").split(",").map((x) => x.trim()).filter(Boolean);
  const want = new Set(s.length ? s : DEFAULT_COLS);
  return COLUMNS.filter((c) => want.has(c.key));
}

/** extra select fields the chosen columns need (beyond the base select). */
export function columnSelect(cols: Col[]): string {
  return [...new Set(cols.map((c) => c.select).filter(Boolean))].join(", ");
}
