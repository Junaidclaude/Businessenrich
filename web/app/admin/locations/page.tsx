import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { ADMIN_PAGE_SIZE, GOOGLE_STATUSES, OVERTURE_STATUSES, locHref, parseLocFilter } from "@/lib/admin";
import EngineBadge from "@/components/admin/EngineBadge";
import LocationsClient, { type LocRow } from "@/components/admin/LocationsClient";
import CountryStateSelect from "@/components/admin/CountryStateSelect";
import KeywordPicker from "@/components/admin/KeywordPicker";
import { placeOf, type KwItem } from "@/lib/keywords";

type KwRow = { id: number; text: string; final_categories: Parameters<typeof placeOf>[0] };

export const dynamic = "force-dynamic";

// Overture = per location (all categories). Google = per location AND keyword (view location_keyword_status).
const COLS =
  "location_id, country, state, city, postcode, coord_flag, overture_status, overture_release, overture_rows, " +
  "keyword_id, keyword, google_status, google_done_at, covered_by_city, covered_km, listings, " +
  "kw_google_rows, kw_overture_rows, kw_matched, kw_with_email, kw_people";

export default async function AdminLocations({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin
  const sp = await searchParams;
  const f = parseLocFilter(sp);
  const kwTyped = (typeof sp.kwt === "string" ? sp.kwt : "").trim().toLowerCase().slice(0, 120);

  // Keywords = the category file (final_categories, ~2,950) + own keywords. Supabase sends max 1,000 rows
  // per request, so they are read in pages.
  const readKeywords = async () => {
    const all: KwRow[] = [];
    for (let from = 0; from < 20000; from += 1000) {
      const r = await supabase.from("keywords")
        .select("id, text, final_categories(name, origin, google_level, google_primary, google_subcategory, overture_hierarchy)")
        .eq("kind", "KEYWORD").eq("is_active", true).order("text").order("id").range(from, from + 999);
      if (r.error) return { data: all, error: r.error };
      all.push(...((r.data ?? []) as unknown as KwRow[]));
      if ((r.data ?? []).length < 1000) break;
    }
    return { data: all, error: null };
  };
  const [groupsRes, kwRes, lastRes] = await Promise.all([
    supabase.rpc("engine_location_groups"),
    readKeywords(),
    supabase.from("tasks").select("keyword_id").order("id", { ascending: false }).limit(1),
  ]);
  const groups = (groupsRes.data ?? []) as { country: string; state: string; locations: number }[];
  const keywords = kwRes.data;
  const lastId = String((lastRes.data?.[0] as { keyword_id?: number } | undefined)?.keyword_id ?? "");
  // which keyword: typed in the search box > kw in the link > the last one searched > the first one
  const kw = (kwTyped ? keywords.find((k) => k.text === kwTyped) : undefined)
    ?? keywords.find((k) => String(k.id) === f.kw) ?? keywords.find((k) => String(k.id) === lastId)
    ?? keywords[0] ?? null;
  const kwItems: KwItem[] = keywords.map((k) => ({ t: k.text, ...placeOf(k.final_categories) }));
  const kwNotFound = kwTyped !== "" && !keywords.some((k) => k.text === kwTyped);
  const filter = { ...f, kw: kw ? String(kw.id) : "" };

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const apply = (q: any) => {
    if (kw) q = q.eq("keyword_id", kw.id);
    if (f.country) q = q.eq("country", f.country);
    if (f.state) q = q.eq("state", f.state);
    if (f.q) q = q.or(`city.ilike.*${f.q}*,postcode.ilike.${f.q}*`); // f.q is cleaned in parseLocFilter
    if (f.ov) q = q.eq("overture_status", f.ov);
    if (f.gg) q = q.eq("google_status", f.gg);
    return q;
  };
  const from = (f.page - 1) * ADMIN_PAGE_SIZE;
  const list = kw
    ? await apply(supabase.from("location_keyword_status").select(COLS, { count: "exact" }))
        .order("country").order("state").order("postcode").order("city").range(from, from + ADMIN_PAGE_SIZE - 1)
    : { data: [], count: 0, error: null };
  const total: number = list.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / ADMIN_PAGE_SIZE));
  const errors = [groupsRes.error?.message, kwRes.error?.message, list.error?.message].filter(Boolean);
  const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";

  return (
    <main className="space-y-3">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Coverage</h1>
          <p className="text-sm text-slate-600">
            <b>{total.toLocaleString()}</b> locations · Overture is per location (all categories) · Google is per
            keyword{kw ? <>: <b>“{kw.text}”</b></> : ""}
          </p>
        </div>
        <EngineBadge supabase={supabase} />
      </header>

      <form method="get" action="/admin/locations" className="flex flex-wrap items-end gap-3 rounded-lg bg-white p-3 shadow-sm">
        <fieldset className="w-full rounded border border-slate-200 px-2 pb-2">
          <legend className="px-1 text-xs text-slate-500">
            Keyword (Google) · {keywords.length.toLocaleString()} from the category file · now: <b>{kw?.text ?? "none"}</b>
          </legend>
          <KeywordPicker items={kwItems} name="kwt" value={kw?.text ?? ""} box={box} />
        </fieldset>
        <CountryStateSelect groups={groups} country={f.country} state={f.state} box={box} />
        <label className="text-xs text-slate-500">City / postcode
          <input name="q" defaultValue={f.q} placeholder="search…" className={`${box} mt-1 block w-44`} />
        </label>
        <label className="text-xs text-slate-500">Overture
          <select name="ov" defaultValue={f.ov} className={`${box} mt-1 block`}>
            <option value="">all</option>
            {OVERTURE_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="text-xs text-slate-500">Google ({kw ? kw.text : "keyword"})
          <select name="gg" defaultValue={f.gg} className={`${box} mt-1 block`}>
            <option value="">all</option>
            {GOOGLE_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <button type="submit" className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">Apply</button>
        <Link href="/admin/locations" className="rounded border border-slate-300 px-3 py-1.5 text-sm">Reset</Link>
      </form>

      {errors.length > 0 && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {errors.join(" | ")}</div>}
      {kwNotFound && (
        <div className="rounded bg-amber-50 p-3 text-sm text-amber-900">
          “{kwTyped}” is not in the keyword list, so the table shows “{kw?.text}”. Pick a name from the list
          (start typing to see matches).
        </div>
      )}
      {keywords.length === 0 && !errors.length && (
        <div className="rounded bg-amber-50 p-3 text-sm text-amber-900">No keyword exists yet. Google status is shown per keyword.</div>
      )}

      <LocationsClient rows={(list.data ?? []) as LocRow[]} total={total} keywordText={kw?.text ?? ""} keywords={kwItems}
                       filter={{ country: f.country, state: f.state, q: f.q, ov: f.ov, gg: f.gg, kw: filter.kw }} />

      {total > 0 && (
        <nav className="flex items-center justify-between text-sm">
          <span className="text-slate-500">
            Page {f.page} of {pages.toLocaleString()} · rows {(from + 1).toLocaleString()}–{Math.min(from + ADMIN_PAGE_SIZE, total).toLocaleString()}
          </span>
          <span className="flex gap-2">
            {f.page > 1 && <Link href={locHref(filter, { page: 1 })} className="rounded border px-2 py-1">« First</Link>}
            {f.page > 1 && <Link href={locHref(filter, { page: f.page - 1 })} className="rounded border px-2 py-1">‹ Previous</Link>}
            {f.page < pages && <Link href={locHref(filter, { page: f.page + 1 })} className="rounded border px-2 py-1">Next ›</Link>}
            {f.page < pages && <Link href={locHref(filter, { page: pages })} className="rounded border px-2 py-1">Last »</Link>}
          </span>
        </nav>
      )}
    </main>
  );
}
