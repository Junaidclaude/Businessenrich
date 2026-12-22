import Link from "next/link";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { ADMIN_PAGE_SIZE, GOOGLE_STATUSES, OVERTURE_STATUSES, locHref, parseLocFilter } from "@/lib/admin";
import EngineBadge from "@/components/admin/EngineBadge";
import LocationsClient, { type LocRow } from "@/components/admin/LocationsClient";
import CountryStateSelect from "@/components/admin/CountryStateSelect";

export const dynamic = "force-dynamic";

const COLS = "location_id, country, state, city, postcode, coord_flag, overture_status, overture_release, google_status, overture_rows, google_rows, matched";

export default async function AdminLocations({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin
  const f = parseLocFilter(await searchParams);

  const groupsRes = await supabase.rpc("engine_location_groups");
  const groups = (groupsRes.data ?? []) as { country: string; state: string; locations: number }[];

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const apply = (q: any) => {
    if (f.country) q = q.eq("country", f.country);
    if (f.state) q = q.eq("state", f.state);
    if (f.q) q = q.or(`city.ilike.*${f.q}*,postcode.ilike.${f.q}*`); // f.q is cleaned in parseLocFilter
    if (f.ov) q = q.eq("overture_status", f.ov);
    if (f.gg) q = q.eq("google_status", f.gg);
    return q;
  };
  const from = (f.page - 1) * ADMIN_PAGE_SIZE;
  const list = await apply(supabase.from("location_status").select(COLS, { count: "exact" }))
    .order("country").order("state").order("postcode").order("city").range(from, from + ADMIN_PAGE_SIZE - 1);
  const total: number = list.count ?? 0;
  const pages = Math.max(1, Math.ceil(total / ADMIN_PAGE_SIZE));
  const errors = [groupsRes.error?.message, list.error?.message].filter(Boolean);
  const box = "rounded border border-slate-300 bg-white px-2 py-1.5 text-sm";

  return (
    <main className="space-y-3">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Locations</h1>
          <p className="text-sm text-slate-600"><b>{total.toLocaleString()}</b> matching</p>
        </div>
        <EngineBadge supabase={supabase} />
      </header>

      <form method="get" action="/admin/locations" className="flex flex-wrap items-end gap-3 rounded-lg bg-white p-3 shadow-sm">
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
        <label className="text-xs text-slate-500">Google
          <select name="gg" defaultValue={f.gg} className={`${box} mt-1 block`}>
            <option value="">all</option>
            {GOOGLE_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <button type="submit" className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white">Apply</button>
        <Link href="/admin/locations" className="rounded border border-slate-300 px-3 py-1.5 text-sm">Reset</Link>
      </form>

      {errors.length > 0 && <div className="rounded bg-red-50 p-3 text-sm text-red-700">Could not read from Supabase: {errors.join(" | ")}</div>}

      <LocationsClient rows={(list.data ?? []) as LocRow[]} total={total} filter={{ country: f.country, state: f.state, q: f.q, ov: f.ov, gg: f.gg }} />

      {total > 0 && (
        <nav className="flex items-center justify-between text-sm">
          <span className="text-slate-500">
            Page {f.page} of {pages.toLocaleString()} · rows {(from + 1).toLocaleString()}–{Math.min(from + ADMIN_PAGE_SIZE, total).toLocaleString()}
          </span>
          <span className="flex gap-2">
            {f.page > 1 && <Link href={locHref(f, { page: 1 })} className="rounded border px-2 py-1">« First</Link>}
            {f.page > 1 && <Link href={locHref(f, { page: f.page - 1 })} className="rounded border px-2 py-1">‹ Previous</Link>}
            {f.page < pages && <Link href={locHref(f, { page: f.page + 1 })} className="rounded border px-2 py-1">Next ›</Link>}
            {f.page < pages && <Link href={locHref(f, { page: pages })} className="rounded border px-2 py-1">Last »</Link>}
          </span>
        </nav>
      )}
    </main>
  );
}
