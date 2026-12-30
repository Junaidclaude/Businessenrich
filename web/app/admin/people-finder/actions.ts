"use server";

// Buttons of Admin > People finder. They run as the LOGGED-IN admin (publishable key + login cookie); the database
// functions (people_find_start / people_find_stop, engine/sql/people_find_1.sql) refuse anyone who is not an admin.
// The search itself runs on the server (engine/people_find.py --serve) or, for LinkedIn, on your PC.
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import { parseCompanyFilters } from "@/lib/companies";
import { applyFilters } from "@/lib/companiesQuery";
import { MAX_CHOICES, sourceOf } from "@/lib/peopleSources";

const BACK = "/admin/people-finder";

async function adminClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) throw new Error("not logged in");
  if (!(await isAdmin(supabase))) throw new Error("no access: you are not in the admins table");
  return supabase;
}

function go(kind: "msg" | "err", text: string, extra: Record<string, string> = {}): never {
  revalidatePath(BACK);
  const p = new URLSearchParams(extra);
  if (text) p.set(kind, text.slice(0, 300));
  redirect(`${BACK}?${p.toString()}`);
}

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Start a people search: the chosen source on the companies matching the form's filters (at most `max`). */
export async function startPeopleFind(fd: FormData): Promise<void> {
  const source = sourceOf(String(fd.get("source") ?? ""));
  if (!source) go("err", "Choose how to find people.");
  const max = MAX_CHOICES.includes(Number(fd.get("max"))) ? Number(fd.get("max")) : 25;
  const sp: Record<string, string> = { f: "1" };
  for (const k of ["q", "grp", "cat", "country", "state", "list"]) sp[k] = String(fd.get(k) ?? "");
  const f = parseCompanyFilters(sp);
  f.bl = false;
  if (source.country) f.country = "";                          // set below: the register's own country
  const noPeople = fd.get("nopeople") === "1";
  const liOnly = source.key === "linkedin" && fd.get("lionly") === "1";
  let ids: number[] = [];
  let id = 0;
  try {
    const supabase = await adminClient();
    // the same filters as the Companies page (lib/companiesQuery), plus what this source needs
    let sel = "id";
    if (f.grp) sel += ", ci:category_items!inner()";
    if (f.list) sel += ", lc:list_companies!inner()";
    if (noPeople) sel += ", np:people()";
    if (liOnly) sel += ", sp:social_profiles!inner()";
    for (let from = 0; from < max; from += 1000) {
      let q = applyFilters(supabase.from("businesses").select(sel), f);
      if (source.key === "website" || (source.key === "linkedin" && !liOnly)) q = q.neq("website_url", "");
      if (liOnly) q = q.eq("sp.platform", "linkedin").eq("sp.kind", "company");
      if (source.country === "UK") q = q.in("country", ["UK", "GB"]);
      else if (source.country) q = q.eq("country", source.country);
      if (noPeople) q = q.is("np", null);
      const { data, error } = await q.order("id").range(from, Math.min(from + 1000, max) - 1);
      if (error) throw new Error(error.message);
      const got = (data ?? []).map((r: { id: number }) => r.id);
      ids = [...ids, ...got];
      if (got.length < 1000) break;
    }
    ids = [...new Set(ids)].slice(0, max);
    if (!ids.length) go("err", "No company matches these filters for this source.");
    const label = [source.label, f.country || source.country, f.state, f.q && `“${f.q}”`].filter(Boolean).join(" · ");
    const { data, error } = await supabase.rpc("people_find_start", {
      p_source: source.key, p_country: source.country, p_ids: ids, p_label: label,
    });
    if (error) throw new Error(error.message);
    id = Number(data);
  } catch (e) {
    if (e && typeof e === "object" && "digest" in e) throw e;   // the redirect above
    go("err", "Could not start the search: " + errText(e));
  }
  go("msg", `Search started for ${ids.length.toLocaleString()} compan${ids.length === 1 ? "y" : "ies"}.`, { job: String(id) });
}

/** Ask the runner to stop a search (a waiting one stops at once). */
export async function stopPeopleFind(fd: FormData): Promise<void> {
  const job = Number(fd.get("job")) || 0;
  try {
    const supabase = await adminClient();
    const { error } = await supabase.rpc("people_find_stop", { p_job: job });
    if (error) throw new Error(error.message);
  } catch (e) {
    go("err", "Could not stop it: " + errText(e), { job: String(job) });
  }
  go("msg", "Stopping: the search ends after the company it is on.", { job: String(job) });
}
