// CSV helpers for the exports. Runs on the server as the logged-in user (RLS), never with a secret key.
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

export const EXPORT_MAX = 10000;

/** One CSV cell. Formula-looking text (= + - @ tab) gets a leading ' so a spreadsheet never runs it. */
export function cell(v: unknown): string {
  let s = v === null || v === undefined ? "" : Array.isArray(v) ? v.join("; ") : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\r\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function toCsv(header: string[], rows: unknown[][]): string {
  return "\uFEFF" + [header, ...rows].map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n"; // BOM: Excel reads UTF-8
}

export function csvResponse(name: string, body: string): Response {
  const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
  return new Response(body, {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="${name}_${stamp}.csv"`,
      "Cache-Control": "no-store",
    },
  });
}

/** The logged-in user's client, or a Response to send back (not logged in / setup problem). */
export async function exportClient() {
  const { env, problem } = readPublicEnv();
  if (!env) return { error: new Response(problem ?? "configuration problem", { status: 500 }) };
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) return { error: new Response("not logged in", { status: 401 }) };
  return { supabase };
}

/** Reads all pages (Supabase sends max 1,000 rows per request) up to EXPORT_MAX rows. */
export async function readAll<T>(page: (from: number, to: number) => PromiseLike<{ data: unknown; error: { message: string } | null }>) {
  const out: T[] = [];
  for (let from = 0; from < EXPORT_MAX; from += 1000) {
    const { data, error } = await page(from, Math.min(from + 999, EXPORT_MAX - 1));
    if (error) return { rows: out, error: error.message };
    const rows = (data ?? []) as T[];
    out.push(...rows);
    if (rows.length < 1000) break;
  }
  return { rows: out, error: null as string | null };
}
