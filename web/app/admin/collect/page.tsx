import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import EngineBadge from "@/components/admin/EngineBadge";
import CollectClient from "@/components/admin/CollectClient";
import { loadFooter, loadKeywordTree, loadPlaceTree } from "./actions";
import type { Collector, PlaceCount, Selection } from "@/lib/collect";

export const dynamic = "force-dynamic";

// Collect: keyword tree x places tree. Google is tracked per keyword x place (tasks); Overture per place x release.
// The layout already checked env, login and admin.
export default async function CollectPage() {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!);

  const selRes = await supabase.from("collect_selection")
    .select("mode, kw_cats, kw_subs, kw_ids, states, loc_ids").eq("id", 1).maybeSingle();
  type SelRow = { mode: string; kw_cats: string[]; kw_subs: string[]; kw_ids: number[]; states: string[]; loc_ids: number[] };
  const s = selRes.data as SelRow | null;
  const selection: Selection = {
    mode: s?.mode === "picked" ? "picked" : "priority",
    cats: s?.kw_cats ?? [], subs: s?.kw_subs ?? [], ids: (s?.kw_ids ?? []).map(Number),
    states: s?.states ?? [], locIds: (s?.loc_ids ?? []).map(Number),
  };

  const [kw, places, footer, pc, col, rel, kwNames] = await Promise.all([
    loadKeywordTree([], selection),
    loadPlaceTree([], selection),
    loadFooter(selection),
    supabase.from("collect_place_counts")
      .select("country, state, locations, overture_done, overture_active, overture_rows").order("country").order("state"),
    supabase.from("collectors")
      .select("id, name, state, status_text, last_seen_at, paused, revoked_at, app_version")
      .is("revoked_at", null).order("last_seen_at", { ascending: false, nullsFirst: false }).limit(50),
    supabase.from("location_stats").select("overture_release").not("overture_release", "is", null)
      .order("updated_at", { ascending: false }).limit(1),
    selection.ids.length
      ? supabase.from("keywords").select("id, text").in("id", selection.ids.slice(0, 500))
      : Promise.resolve({ data: [], error: null }),
  ]);

  const errors = [selRes.error && `collect_selection: ${selRes.error.message}`, kw.error, places.error, footer.error,
    pc.error && `collect_place_counts: ${pc.error.message}`, col.error && `collectors: ${col.error.message}`,
    rel.error && `location_stats: ${rel.error.message}`].filter(Boolean) as string[];
  const release = ((rel.data ?? [])[0] as { overture_release?: string } | undefined)?.overture_release ?? null;
  const names = Object.fromEntries(((kwNames.data ?? []) as { id: number; text: string }[]).map((k) => [String(k.id), k.text]));

  return (
    <main className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Collect</h1>
          <p className="text-sm text-slate-600">
            Search Google Maps for new businesses: the keywords and places picked, most important first. Keywords come
            from your category list (Business Category › Subcategory › keyword). Overture is downloaded per place.
          </p>
        </div>
        <EngineBadge supabase={supabase} />
      </header>

      {errors.length > 0 && (
        <div className="rounded bg-red-50 p-3 text-sm text-red-700">
          Could not read from Supabase: {errors.join(" | ")}
          {errors.some((e) => /collect_|does not exist|schema cache/i.test(e)) &&
            <> — have <code>engine/sql/collect_1.sql</code>, <code>collect_3.sql</code> and <code>collect_5.sql</code> been run?</>}
        </div>
      )}

      <CollectClient
        initialSelection={selection}
        initialKw={kw.data ?? { roots: [], kids: {} }}
        initialPlaces={places.data ?? { roots: [], kids: {} }}
        initialFooter={footer.data ?? null}
        initialKwNames={names}
        placeCounts={(pc.data ?? []) as PlaceCount[]}
        collectors={(col.data ?? []) as Collector[]}
        release={release}
      />
    </main>
  );
}
