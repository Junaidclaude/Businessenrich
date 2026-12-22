"use server";

// Server actions of the admin pages. They run as the LOGGED-IN USER (publishable key + login cookie):
// creating a job and pause / cancel / resume only work through the admin policies in the database.
import { revalidatePath } from "next/cache";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { JOB_TYPES, isAdmin, makeEstimate, parseLocFilter, selectionParams, type Estimate, type JobType, type Selection } from "@/lib/admin";

async function adminClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) throw new Error("not logged in");
  if (!(await isAdmin(supabase))) throw new Error("no access: you are not in the admins table");
  return supabase;
}

function cleanSelection(sel: Selection): Selection {
  if (sel.ids && sel.ids.length) {
    const ids = sel.ids.map(Number).filter((x) => Number.isInteger(x) && x > 0).slice(0, 20000);
    return { ids };
  }
  const f = sel.filter ?? { country: "", state: "", q: "", ov: "", gg: "", kw: "" };
  // same cleaning as parseLocFilter (values from the browser are never trusted)
  const sp: Record<string, string> = { country: String(f.country || ""), state: String(f.state || ""), q: String(f.q || ""),
                                       ov: String(f.ov || ""), gg: String(f.gg || ""), kw: String(f.kw || "") };
  const p = parseLocFilter(sp);
  return { filter: { country: p.country, state: p.state, q: p.q, ov: p.ov, gg: p.gg, kw: p.kw } };
}

/** The job's keyword: an existing keyword (id) or new text (created by engine_create_job). The Google filter of a
 *  selection belongs to the page's keyword, so a different job keyword with a Google filter is refused. */
async function resolveKeyword(supabase: Awaited<ReturnType<typeof adminClient>>, text: string, sel: Selection) {
  const t = text.trim().replace(/\s+/g, " ").toLowerCase().slice(0, 80);
  let id: number | null = null;
  if (t) {
    const { data, error } = await supabase.from("keywords").select("id").eq("kind", "KEYWORD").eq("text", t).limit(1);
    if (error) throw new Error("keywords: " + error.message);
    id = data?.length ? Number(data[0].id) : null;
  }
  const f = sel.filter;
  if (f?.gg && f.kw && String(id ?? "") !== f.kw)
    throw new Error("The Google filter on this page is for another keyword. Use the same keyword, or clear the Google filter.");
  return { id, text: t };
}

function cleanType(t: string): JobType {
  if (!(JOB_TYPES as readonly string[]).includes(t)) throw new Error("unknown job type");
  return t as JobType;
}

export async function estimateJob(sel: Selection, type: string, keyword = ""): Promise<{ estimate?: Estimate; error?: string }> {
  try {
    const supabase = await adminClient();
    const s = cleanSelection(sel);
    const t = cleanType(type);
    const kw = await resolveKeyword(supabase, keyword, s);
    return { estimate: await makeEstimate(supabase, s, t, kw) };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

export async function createJob(sel: Selection, type: string, keyword: string): Promise<{ jobId?: number; error?: string }> {
  try {
    const supabase = await adminClient();
    const s = cleanSelection(sel);
    const t = cleanType(type);
    // the estimate is made again here (never trusted from the browser); blocked when it would pass the limit
    const kw = await resolveKeyword(supabase, keyword, s);
    const est = await makeEstimate(supabase, s, t, kw);
    if (!est.ok) return { error: "Not created: " + est.reason };
    const { data, error } = await supabase.rpc("engine_create_job", {
      ...selectionParams(s, kw.id),
      p_type: t,
      p_keyword_text: kw.text,
      p_selection: s.ids ? { ids: s.ids.length <= 200 ? s.ids : s.ids.slice(0, 200), count: s.ids.length } : { filter: s.filter },
      p_estimate: est,
    });
    if (error) return { error: error.message };
    revalidatePath("/admin/jobs");
    revalidatePath("/admin/locations");
    return { jobId: Number(data) };
  } catch (e) {
    return { error: (e as Error).message };
  }
}

/** Pause / Cancel / Resume. The database trigger allows only: queued|running -> paused|cancelled, paused -> queued|cancelled. */
export async function setJobStatus(formData: FormData): Promise<void> {
  const id = Number(formData.get("id"));
  const status = String(formData.get("status"));
  if (!Number.isInteger(id) || !["paused", "cancelled", "queued"].includes(status)) return;
  const supabase = await adminClient();
  const { error } = await supabase.from("jobs").update({ status }).eq("id", id);
  if (error) throw new Error(`job ${id}: ${error.message}`);
  revalidatePath("/admin/jobs");
  revalidatePath("/admin/locations");
}
