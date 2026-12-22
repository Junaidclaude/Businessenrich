"use server";

// U3 admin actions (Review queue, Settings). They run as the LOGGED-IN ADMIN (publishable key + login cookie):
// a decision is only RECORDED here (engine_decide_merge); the merge itself is done by the worker on the PC.
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";

async function adminClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) throw new Error("not logged in");
  if (!(await isAdmin(supabase))) throw new Error("no access: you are not in the admins table");
  return supabase;
}

/** Form action: accept / reject / clear one review item. */
export async function decideMerge(formData: FormData) {
  const id = Number(formData.get("id"));
  const decision = String(formData.get("decision") ?? "");
  const tab = String(formData.get("tab") ?? "todo").replace(/[^a-z]/g, "");
  let msg = "";
  if (!Number.isInteger(id) || id <= 0 || !["accept", "reject", ""].includes(decision)) {
    msg = "bad request";
  } else {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("engine_decide_merge", { p_id: id, p_decision: decision, p_note: "" });
    msg = error ? `error: ${error.message}` : `#${id} ${data}`;
  }
  revalidatePath("/admin/review");
  redirect(`/admin/review?tab=${tab}&msg=${encodeURIComponent(msg)}`);
}

const NUM: Record<string, [number, number, boolean]> = {   // [min, max, integer]
  size_limit_mb: [1, 400, false], poll_seconds: [5, 600, true], margin_deg: [0, 2, false],
  max_tile_w: [0.1, 10, false], max_tile_h: [0.1, 10, false],
  google_radius_km: [1, 20, false], google_zoom: [10, 17, true], cover_km: [0, 20, false],
};

/** Form action: save engine settings (the admin update policy on engine_settings decides who may). */
export async function saveSettings(formData: FormData) {
  const body: Record<string, number> = {};
  const bad: string[] = [];
  for (const [k, [min, max, int]] of Object.entries(NUM)) {
    const raw = String(formData.get(k) ?? "").trim();
    const v = Number(raw);
    if (raw === "" || !Number.isFinite(v) || v < min || v > max || (int && !Number.isInteger(v))) bad.push(`${k} (${min}–${max})`);
    else body[k] = v;
  }
  if (bad.length) redirect(`/admin/settings?msg=${encodeURIComponent("not saved, check: " + bad.join(", "))}`);
  const supabase = await adminClient();
  const { error } = await supabase.from("engine_settings").update({ ...body, updated_at: new Date().toISOString() }).eq("id", 1);
  revalidatePath("/admin/settings");
  redirect(`/admin/settings?msg=${encodeURIComponent(error ? "error: " + error.message : "saved")}`);
}
