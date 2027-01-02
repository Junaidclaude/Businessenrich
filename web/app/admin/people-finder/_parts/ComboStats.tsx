import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import { patternExample } from "@/lib/emailFinder";
import type { Cand } from "@/lib/peopleEmail";

// Find email > which combinations find emails: from every finished search with a clear mail-server answer
// (verified / worked / not found), each guessed address by its combination (Cand.p; step 2, v, and step 3, u, apart):
// asked = it was asked at the mail server, found = it was the address found, left out = planned but not asked.

type Row = { key: string; asked: number; found: number; left: number };
const th = "px-2 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const td = "border-t border-slate-100 px-2 py-1.5";

export default async function ComboStats({ supabase, combos, live }: { supabase: SupabaseClient; combos: string[]; live: boolean }) {
  const { data, error } = await supabase.from("people_email_finds").select("cands, result, best_email")
    .eq("status", "done").in("result", ["verified", "worked", "not_found"]).order("id", { ascending: false }).limit(2000);
  if (error) return null;
  const finds = (data ?? []) as { cands: Cand[]; result: string; best_email: string }[];
  const rows = new Map<string, Row>(combos.map((k) => [k, { key: k, asked: 0, found: 0, left: 0 }]));
  for (const f of finds) {
    for (const c of f.cands ?? []) {
      if (!c.p) continue;
      const key = c.v ? `${c.p} · step 2` : c.u ? `${c.p} · step 3` : c.p;
      const r = rows.get(key) ?? rows.set(key, { key, asked: 0, found: 0, left: 0 }).get(key)!;
      if (!c.a) { r.left++; continue; }
      r.asked++;
      if (f.result !== "not_found" && c.e === f.best_email) r.found++;
    }
  }
  const list = [...rows.values()].sort((a, b) => b.found - a.found || b.asked - a.asked);

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between gap-2 px-4 py-2.5">
        <h2 className="text-sm font-semibold text-slate-900">Which combinations find emails <span className="font-normal text-slate-500">· {finds.length} people checked</span></h2>
        {live && <AutoRefresh seconds={10} />}
      </div>
      <div className="max-h-80 overflow-auto">
        <table className="w-full text-sm">
          <thead><tr><th className={th}>Combination</th><th className={th}>Asked</th><th className={th}>Found</th><th className={th}>Found %</th><th className={th}>Left out</th></tr></thead>
          <tbody>
            {list.map((r) => (
              <tr key={r.key} className={r.asked === 0 ? "text-slate-400" : "text-slate-800"}>
                <td className={td}>{r.key} <span className="text-[11px] text-slate-400">{patternExample(r.key.split(" ")[0])}</span></td>
                <td className={`${td} tabular-nums`}>{r.asked}</td>
                <td className={`${td} tabular-nums font-semibold ${r.found ? "text-emerald-700" : ""}`}>{r.found}</td>
                <td className={`${td} tabular-nums`}>{r.asked ? `${Math.round((r.found / r.asked) * 100)}%` : "—"}</td>
                <td className={`${td} tabular-nums text-slate-500`}>{r.left}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
