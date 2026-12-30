"use server";

// Buttons of Admin > People finder. They run as the LOGGED-IN admin (publishable key + login cookie); the database
// functions (people_find_start / people_find_stop, engine/sql/people_find_1.sql) refuse anyone who is not an admin.
// The search itself runs on the server (engine/people_find.py --serve) or, for LinkedIn, on your PC.
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import type { SupabaseClient } from "@supabase/supabase-js";
import { likeText, parseCompanyFilters } from "@/lib/companies";
import { applyFilters } from "@/lib/companiesQuery";
import { domainOf, findLabel, isFreeDomain, patternList } from "@/lib/emailFinder";
import { DomainMemo, EMAIL_MAX_CHOICES, LEVELS, LEVEL_RANK, RECENT_DAYS, planPerson } from "@/lib/peopleEmail";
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

type EmailPerson = {
  id: number; first_name: string; last_name: string | null; seniority: string;
  b: { website_url: string | null } | null;
};

/** one person of a Find email search: the plan (lib/peopleEmail.ts), the Email finder search with the addresses to
 *  ask (if any), and the people_email_finds row engine/people_find.py finishes */
async function emailOne(sb: SupabaseClient, memo: DomainMemo, p: EmailPerson, pos: number, batch: number,
                        keys: string[], neededOnly: boolean): Promise<"started" | "skipped" | "failed"> {
  const domain = domainOf(p.b?.website_url ?? "");
  const base = { batch_id: batch, person_id: p.id, pos, domain };
  const save = async (row: Record<string, unknown>) => {
    const r = await sb.from("people_email_finds").insert({ ...base, ...row });
    if (r.error) throw new Error(r.error.message);
  };
  if (!domain || isFreeDomain(domain)) {
    await save({ rule: "skip", status: "skipped", detail: domain ? `${domain} is a free mail provider` : "the company's website is not a domain" });
    return "skipped";
  }
  try {
    const first = p.first_name, last = p.last_name ?? "";
    const plan = await planPerson(sb, memo, first, last, domain, keys, neededOnly);
    const row = { rule: plan.rule, asked: plan.ask.length, total: plan.cands.length, cands: plan.cands };
    if (plan.rule === "skip") {
      await save({ ...row, status: "skipped", detail: plan.detail });
      return "skipped";
    }
    let job: number | null = null;
    if (plan.ask.length) {
      const { data, error } = await sb.rpc("email_verify_emails", {
        p_label: findLabel(first, last, domain), p_rows: plan.ask.map((e) => ({ e, c: "", w: "" })),
      });
      if (error) throw new Error(error.message);
      job = Number(data);
      // the Email finder's own record: its Find tab shows the search, and later searches on the domain learn from it
      await sb.from("email_finder_searches").insert({
        job_id: job, domain, first_name: first, last_name: last, guess: plan.guess, guess_why: plan.why.slice(0, 300),
        known: plan.known, profiles: plan.profiles,
      });
    }
    await save({ ...row, job_id: job, status: "checking" });   // no job (accept-all domain): saved from the guesses
    return "started";
  } catch (e) {
    await save({ status: "failed", detail: errText(e).slice(0, 300) }).catch(() => undefined);
    return "failed";
  }
}

/** Find email: the best address of the chosen people (at most `max`). Each person is an Email finder search on the
 *  company's domain where only what is needed is asked at the mail server; engine/people_find.py --serve saves the
 *  best address on the person when the check is done. */
export async function findPeopleEmails(fd: FormData): Promise<void> {
  const back = { tab: "email" };
  const max = EMAIL_MAX_CHOICES.includes(Number(fd.get("max"))) ? Number(fd.get("max")) : 5;
  const keys = patternList(fd.get("combos") as string | null);
  if (!keys.length) go("err", "Choose at least one combination.", back);
  const neededOnly = fd.get("needed") === "1";
  const level = LEVELS.find((l) => l.key === String(fd.get("level") ?? "")) ?? LEVELS[0];
  const q = String(fd.get("q") ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
  const fromJob = Number(fd.get("job")) || 0;
  const noEmail = fd.get("noemail") === "1";
  const notRecent = fd.get("recent") === "1";
  let batch = 0;
  const got = { started: 0, skipped: 0, failed: 0 };
  try {
    const supabase = await adminClient();
    let sel = supabase.from("people")
      .select("id, first_name, last_name, seniority, b:businesses!inner(website_url)")
      .eq("is_person", true).is("duplicate_of", null).neq("first_name", "").neq("b.website_url", "");
    if (q) sel = sel.ilike("b.name", `%${likeText(q)}%`);
    if (fromJob) sel = sel.eq("source_job_id", fromJob);
    if (level.take.length) sel = sel.in("seniority", level.take);
    if (noEmail) sel = sel.is("email", null);
    if (notRecent) {
      // a settled answer is kept 30 days; "no clear answer" (often greylisting) may be asked again the next day
      const since = new Date(Date.now() - RECENT_DAYS * 86_400_000).toISOString();
      const day = new Date(Date.now() - 86_400_000).toISOString();
      sel = sel.or(`email_checked_at.is.null,email_checked_at.lt.${since},and(email_status.eq.no_answer,email_checked_at.lt.${day})`);
    }
    const [found, busy] = await Promise.all([
      sel.order("id").limit(2000),
      supabase.from("people_email_finds").select("person_id").eq("status", "checking").limit(2000),
    ]);
    if (found.error) throw new Error(found.error.message);
    const inWork = new Set(((busy.data ?? []) as { person_id: number }[]).map((r) => r.person_id));
    const people = ((found.data ?? []) as unknown as EmailPerson[]).filter((p) => !inWork.has(p.id))
      .sort((a, b) => (LEVEL_RANK[a.seniority] ?? 10) - (LEVEL_RANK[b.seniority] ?? 10) || a.id - b.id)
      .slice(0, max);
    if (!people.length) go("err", "No person matches. They need a first name and a company website.", back);
    const label = [
      `${people.length} ${people.length === 1 ? "person" : "people"}`, q && `“${q}”`, level.key && level.label.split(" (")[0],
      fromJob && `people search #${fromJob}`,
    ].filter(Boolean).join(" · ");
    const b = await supabase.from("people_email_batches")
      .insert({ label, combos: keys.join(","), needed_only: neededOnly, total: people.length }).select("id").single();
    if (b.error) throw new Error(b.error.message);
    batch = Number(b.data.id);
    const memo = new DomainMemo(supabase);
    // 4 at a time: each one asks Gravatar / keys.openpgp.org about its guesses (a company's pages are read once)
    for (let i = 0; i < people.length; i += 4) {
      const res = await Promise.all(people.slice(i, i + 4).map((p, k) => emailOne(supabase, memo, p, i + k + 1, batch, keys, neededOnly)));
      for (const r of res) got[r] += 1;
    }
  } catch (e) {
    if (e && typeof e === "object" && "digest" in e) throw e;   // the redirect above
    go("err", "Could not start the email search: " + errText(e), batch ? { ...back, eb: String(batch) } : back);
  }
  const parts = [
    got.started && `${got.started} searched`, got.skipped && `${got.skipped} skipped`, got.failed && `${got.failed} could not start`,
  ].filter(Boolean).join(", ");
  go("msg", `Email search started: ${parts}.`, { ...back, eb: String(batch) });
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
