import type { SupabaseClient } from "@supabase/supabase-js";
import { PATTERN_KEYS } from "./emailFinder";

// People finder > Find email > Settings (email_find_settings, engine/sql/people_find_8.sql, step3: people_find_9.sql; the mail server pacing is
// email_pacing). Read by the Find email searches before a run; without the table the defaults below are used.

export type FindSettings = {
  combos: string[]; only_needed: boolean; step2: boolean; step2_max: number; middle_names: boolean; step3: boolean;
  learn_format: boolean; learn_verified: boolean;
};
export type Pace = { provider: string; per_batch: number | null; wait_minutes: number; silent_after: number; silent_pause_minutes: number };

export const FIND_DEFAULTS: FindSettings = {
  combos: [], only_needed: true, step2: true, step2_max: 9, middle_names: true, step3: false, learn_format: false, learn_verified: false,
};

/** the formats a search asks: the chosen ones, else the usual 13 */
export const combosOf = (s: FindSettings) => (s.combos.length ? s.combos : PATTERN_KEYS);

export async function readFindSettings(sb: SupabaseClient): Promise<{ s: FindSettings; missing: boolean }> {
  const { data, error } = await sb.from("email_find_settings").select("*").eq("id", 1).maybeSingle();
  if (error || !data) return { s: FIND_DEFAULTS, missing: !!error };
  return { s: { ...FIND_DEFAULTS, ...(data as Partial<FindSettings>), combos: (data.combos as string[] | null) ?? [] }, missing: false };
}

export async function readPacing(sb: SupabaseClient): Promise<{ rows: Pace[]; missing: boolean }> {
  const { data, error } = await sb.from("email_pacing").select("provider, per_batch, wait_minutes, silent_after, silent_pause_minutes");
  // 'other' (every provider without a row of its own) last
  const rows = ((data ?? []) as Pace[]).sort((a, b) => Number(a.provider === "other") - Number(b.provider === "other") || a.provider.localeCompare(b.provider));
  return { rows, missing: !!error };
}
