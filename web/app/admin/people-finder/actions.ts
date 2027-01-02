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
import { PATTERN_KEYS, cleanPattern, domainOf, findLabel, isFreeDomain, makeLocal, nameParts, patternList, patternOf } from "@/lib/emailFinder";
import { DomainMemo, EMAIL_MAX_CHOICES, LEVELS, LEVEL_RANK, formatPeople, planPerson } from "@/lib/peopleEmail";
import { EMAIL_TICK_MAX, applyPeople, emailPickQuery, parseEmailPick, peopleSelect } from "@/lib/peopleEmailPick";
import { applyPick, parsePick, pickQuery, pickSelect } from "@/lib/peoplePick";
import { LINKEDIN_CHOICES, LINKEDIN_DAY_MAX, MAX_CHOICES, sourceOf } from "@/lib/peopleSources";
import { type FindSettings, combosOf, readFindSettings } from "@/lib/findSettings";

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

/** back to the Find people (or Find email) tab with its filters (query = the filters' query string) */
function goPick(query: string, kind: "msg" | "err", text: string, extra: Record<string, string> = {}): never {
  revalidatePath(BACK);
  const p = new URLSearchParams(query);
  for (const k of ["msg", "err", "job", "eb"]) p.delete(k);
  for (const [k, v] of Object.entries(extra)) p.set(k, v);
  if (text) p.set(kind, text.slice(0, 300));
  redirect(`${BACK}?${p.toString()}`);
}

/** Start a people search with the chosen source: on the ticked companies (mode selected), or on every company that
 *  matches the Find people filters (mode all, at most `max`; lib/peoplePick.ts). */
export async function startPeopleFind(fd: FormData): Promise<void> {
  const query = String(fd.get("query") ?? "").slice(0, 4000);
  const sp: Record<string, string[]> = {};
  for (const [k, v] of new URLSearchParams(query)) (sp[k] ??= []).push(v);
  const f = parsePick(sp);
  const back = pickQuery({ ...f, page: f.page });
  const source = sourceOf(String(fd.get("source") ?? ""));
  if (!source) goPick(back, "err", "Choose how to find people.");
  const mode = String(fd.get("mode") ?? "") === "all" ? "all" : "selected";
  // LinkedIn goes slowly (20 companies a day on your PC): a search of it holds at most 20 companies
  const li = source.key === "linkedin";
  const choices = li ? LINKEDIN_CHOICES : MAX_CHOICES;
  const max = choices.includes(Number(fd.get("max"))) ? Number(fd.get("max")) : choices[0];
  let ids: number[] = [];
  let id = 0;
  try {
    const supabase = await adminClient();
    if (mode === "selected") {
      ids = [...new Set(fd.getAll("ids").map(Number).filter((n) => Number.isInteger(n) && n > 0))].slice(0, li ? LINKEDIN_DAY_MAX : 5000);
      if (!ids.length) goPick(back, "err", "Tick some companies first.");
    } else {
      // what the source needs on top of the filters: a website (website; LinkedIn finds the page there), its country
      const g = { ...f, web: f.web || source.key === "website" || (source.key === "linkedin" && !f.li) };
      if (source.country) g.cty = [source.country];
      for (let from = 0; from < max; from += 1000) {
        const { data, error } = await applyPick(supabase.from("businesses").select(pickSelect(g, false)), g, false)
          .order("name").order("id").range(from, Math.min(from + 1000, max) - 1);
        if (error) throw new Error(error.message);
        const got = (data ?? []).map((r: { id: number }) => r.id);
        ids = [...ids, ...got];
        if (got.length < 1000) break;
      }
      ids = [...new Set(ids)].slice(0, max);
      if (!ids.length) goPick(back, "err", "No company matches these filters for this source.");
    }
    const label = mode === "selected"
      ? `${source.label} · ${ids.length.toLocaleString()} ticked`
      : [source.label, (source.country ? [source.country] : f.cty).join(" / "), f.st.length <= 3 ? f.st.join(", ") : `${f.st.length} states`,
         f.grp.length && `${f.grp.length} categor${f.grp.length === 1 ? "y" : "ies"}`, f.q && `“${f.q}”`,
         f.pp === "none" && "no people yet"].filter(Boolean).join(" · ");
    const { data, error } = await supabase.rpc("people_find_start", {
      p_source: source.key, p_country: source.country, p_ids: ids, p_label: label.slice(0, 120),
    });
    if (error) throw new Error(error.message);
    id = Number(data);
  } catch (e) {
    if (e && typeof e === "object" && "digest" in e) throw e;   // the redirect above
    goPick(back, "err", "Could not start the search: " + errText(e));
  }
  goPick(back, "msg", `Search started for ${ids.length.toLocaleString()} compan${ids.length === 1 ? "y" : "ies"}.`, { job: String(id) });
}

type EmailPerson = {
  id: number; name: string; first_name: string; last_name: string | null; seniority: string;
  b: { website_url: string | null } | null;
};

/** one person of a Find email search: the plan (lib/peopleEmail.ts), the Email finder search with the addresses to
 *  ask (if any), and the people_email_finds row engine/people_find.py finishes */
async function emailOne(sb: SupabaseClient, memo: DomainMemo, p: EmailPerson, pos: number, batch: number,
                        keys: string[], neededOnly: boolean, set: FindSettings): Promise<"started" | "skipped" | "failed"> {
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
    const plan = await planPerson(sb, memo, first, last, domain, keys, neededOnly,
                                  { full: p.name, step2: set.step2, step2Max: set.step2_max, middle: set.middle_names });
    const mail = plan.domain;                                   // a taught format may name another mail domain
    const row = { rule: plan.rule, asked: plan.ask.length, total: plan.cands.length, cands: plan.cands, domain: mail };
    if (plan.rule === "skip") {
      await save({ ...row, status: "skipped", detail: plan.detail });
      return "skipped";
    }
    let job: number | null = null;
    if (plan.ask.length) {
      const { data, error } = await sb.rpc("email_verify_emails", {
        p_label: findLabel(first, last, mail), p_rows: plan.ask.map((e) => ({ e, c: "", w: "" })),
      });
      if (error) throw new Error(error.message);
      job = Number(data);
      // the Email finder's own record: its Find tab shows the search, and later searches on the domain learn from it
      await sb.from("email_finder_searches").insert({
        job_id: job, domain: mail, first_name: first, last_name: last, guess: plan.guess, guess_why: plan.why.slice(0, 300),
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

type Got = { started: number; skipped: number; failed: number };

/** a Find email search of these people (people_email_batches + one people_email_finds row each) -> its id */
async function runBatch(sb: SupabaseClient, people: EmailPerson[], label: string, keys: string[], neededOnly: boolean,
                        set: FindSettings, got: Got): Promise<number> {
  const b = await sb.from("people_email_batches")
    .insert({ label: label.slice(0, 200), combos: keys.join(","), needed_only: neededOnly, total: people.length }).select("id").single();
  if (b.error) throw new Error(b.error.message);
  const batch = Number(b.data.id);
  const memo = new DomainMemo(sb);
  // 4 at a time: each one asks Gravatar / keys.openpgp.org about its guesses (a company's pages are read once)
  for (let i = 0; i < people.length; i += 4) {
    const res = await Promise.all(people.slice(i, i + 4).map((p, k) => emailOne(sb, memo, p, i + k + 1, batch, keys, neededOnly, set)));
    for (const r of res) got[r] += 1;
  }
  return batch;
}

const gotText = (got: Got) => [
  got.started && `${got.started} searched`, got.skipped && `${got.skipped} skipped`, got.failed && `${got.failed} could not start`,
].filter(Boolean).join(", ");

/** Find email: the best address of the chosen people. The ticked people, the people of the ticked companies (at most
 *  EMAIL_TICK_MAX, the most senior first), or all that match the filters (at most `max`; lib/peopleEmailPick.ts).
 *  Each person is an Email finder search on the company's domain where only what is needed is asked at the mail
 *  server; engine/people_find.py --serve saves the best address on the person when the check is done. */
export async function findPeopleEmails(fd: FormData): Promise<void> {
  const query = String(fd.get("query") ?? "").slice(0, 4000);
  const sp: Record<string, string[]> = {};
  for (const [k, v] of new URLSearchParams(query)) (sp[k] ??= []).push(v);
  const f = parseEmailPick(sp);
  const back = emailPickQuery(f);
  const mode = String(fd.get("mode") ?? "") === "all" ? "all" : "selected";
  const max = mode === "selected" ? EMAIL_TICK_MAX
    : EMAIL_MAX_CHOICES.includes(Number(fd.get("max"))) ? Number(fd.get("max")) : 5;
  const ids = [...new Set(fd.getAll("ids").map(Number).filter((n) => Number.isInteger(n) && n > 0))].slice(0, 500);
  if (mode === "selected" && !ids.length) goPick(back, "err", `Tick some ${f.view} first.`);
  let batch = 0;
  const got: Got = { started: 0, skipped: 0, failed: 0 };
  try {
    const supabase = await adminClient();
    const { s: set } = await readFindSettings(supabase);       // Find email > Settings
    let sel;
    if (mode === "selected" && f.view === "people") {
      // exactly the ticked people (real people with a first name, at a company with a website)
      sel = supabase.from("people").select("id, name, first_name, last_name, seniority, b:businesses!inner(website_url)")
        .in("id", ids).eq("is_person", true).is("duplicate_of", null).neq("first_name", "").neq("b.website_url", "");
    } else {
      sel = applyPeople(supabase.from("people").select(peopleSelect(f, false)), f);
      if (mode === "selected") sel = sel.in("business_id", ids);
    }
    const [found, busy] = await Promise.all([
      sel.order("id").limit(2000),
      supabase.from("people_email_finds").select("person_id").eq("status", "checking").limit(2000),
    ]);
    if (found.error) throw new Error(found.error.message);
    const inWork = new Set(((busy.data ?? []) as { person_id: number }[]).map((r) => r.person_id));
    const all = (found.data ?? []) as unknown as EmailPerson[];
    const people = all.filter((p) => !inWork.has(p.id))
      .sort((a, b) => (LEVEL_RANK[a.seniority] ?? 10) - (LEVEL_RANK[b.seniority] ?? 10) || a.id - b.id)
      .slice(0, max);
    if (!people.length) {
      goPick(back, "err", all.length ? "These people are being searched already." : "No person matches. They need a first name and a company website.");
    }
    const level = LEVELS.find((l) => l.key === f.level);
    const n = `${people.length} ${people.length === 1 ? "person" : "people"}`;
    const label = mode === "selected"
      ? (f.view === "people" ? `${n} ticked` : `${n} of ${ids.length} ticked compan${ids.length === 1 ? "y" : "ies"}`)
      : [n, f.q && `“${f.q}”`, f.cty.join(" / "), f.grp.length && `${f.grp.length} categor${f.grp.length === 1 ? "y" : "ies"}`,
         level?.key && level.label.split(" (")[0], f.em === "co" && "nobody at the company has an email",
         f.em === "has" && "had an email", f.pj && `people search #${f.pj}`].filter(Boolean).join(" · ");
    batch = await runBatch(supabase, people, label, combosOf(set), set.only_needed, set, got);
  } catch (e) {
    if (e && typeof e === "object" && "digest" in e) throw e;   // the redirect above
    goPick(back, "err", "Could not start the email search: " + errText(e), batch ? { eb: String(batch) } : {});
  }
  goPick(back, "msg", `Email search started: ${gotText(got)}.`, { eb: String(batch) });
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

/** Find email > Teach the format: the address format of a company, read from one address you know there and its
 *  owner's name (or written as a format: f2l2, first.last). Only the format is kept (engine/sql/people_find_4.sql);
 *  Find email then asks only that address of the company's people. */
export async function teachFormat(fd: FormData): Promise<void> {
  const back = backOf(fd);
  const example = String(fd.get("example") ?? "").trim().toLowerCase().slice(0, 200);
  const first = String(fd.get("first") ?? "").trim().slice(0, 60), last = String(fd.get("last") ?? "").trim().slice(0, 60);
  const at = example.indexOf("@");
  const mail = at > 0 ? domainOf(example.slice(at + 1)) : "";
  const site = domainOf(String(fd.get("site") ?? "").trim()) || mail;
  if (!site) goPick(back, "err", "Write the company's website (or an example address).");
  if (isFreeDomain(site) || (mail && isFreeDomain(mail))) goPick(back, "err", `${mail || site} is a free mail provider, not a company's format.`);
  let pattern = "";
  if (at > 0) {
    if (!mail || !/^[a-z0-9._+-]+$/.test(example.slice(0, at))) goPick(back, "err", "That does not look like an email address.");
    if (!nameParts(first).length) goPick(back, "err", "Write the first and last name of the person whose address it is.");
    pattern = patternOf(example.slice(0, at), first, last);
    if (!pattern) goPick(back, "err", "Could not read a format from that address and name. Check the name, or write the format (like f2l2).");
  } else {
    pattern = cleanPattern(example);
    if (!pattern) goPick(back, "err", "Write an example address, or a format with first, last, f, l, f2, l2 and . _ - (like first.last).");
  }
  const mailDomain = mail && mail !== site ? mail : "";
  const verified = fd.get("verified") === "1";
  try {
    const supabase = await adminClient();
    const { error } = await supabase.from("email_formats").upsert(
      { domain: site, pattern, mail_domain: mailDomain, verified, active: true, updated_at: new Date().toISOString() },
      { onConflict: "domain,pattern" });
    if (error) {
      if (/'(verified|active)' column/.test(error.message)) throw new Error("Run engine/sql/people_find_6.sql first (verified / turned off).");
      if (/does not exist|schema cache|could not find/i.test(error.message)) throw new Error("The table for formats is not there yet: run engine/sql/people_find_4.sql.");
      throw new Error(error.message);
    }
  } catch (e) {
    goPick(back, "err", `Could not save the format: ${errText(e)}`);
  }
  goPick(back, "msg", `Format saved${verified ? " as verified" : ""}: ${site} uses ${pattern} (Jane Smith = ${makeLocal(pattern, "jane", "smith")}@${mailDomain || site}).`);
}

/** the filters to go back to (the form's hidden query) */
function backOf(fd: FormData): string {
  const sp: Record<string, string[]> = {};
  for (const [k, v] of new URLSearchParams(String(fd.get("query") ?? "").slice(0, 4000))) (sp[k] ??= []).push(v);
  return emailPickQuery(parseEmailPick(sp));
}

/** Company email formats > Turn off / Turn on (a wrong format is turned off, not deleted). */
export async function setFormatActive(fd: FormData): Promise<void> {
  const back = backOf(fd);
  const id = Number(fd.get("id"));
  const domain = domainOf(String(fd.get("domain") ?? ""));
  const active = fd.get("active") === "1";
  try {
    const supabase = await adminClient();
    const q = supabase.from("email_formats").update({ active, updated_at: new Date().toISOString() });
    const { error } = await (id ? q.eq("id", id) : q.eq("domain", domain));
    if (error) throw new Error(/active/.test(error.message) ? "Run engine/sql/people_find_6.sql first." : error.message);
  } catch (e) {
    goPick(back, "err", `Could not change the format: ${errText(e)}`);
  }
  goPick(back, "msg", `Format turned ${active ? "on" : "off"}.`);
}

/** Find email > Settings (the popup): everything a search does, saved before a run. One form: email_find_settings
 *  (engine/sql/people_find_8.sql) and the mail server pacing rows (email_pacing, people_find_7.sql; a new provider name
 *  adds a row, the same name in other letters is the same row). */
export async function saveFindSettings(fd: FormData): Promise<void> {
  const back = backOf(fd);
  const num = (raw: FormDataEntryValue | null, what: string, lo: number, hi: number, empty: number | null) => {
    const t = String(raw ?? "").trim();
    if (!t) return empty;
    const v = Math.round(Number(t));
    if (!Number.isFinite(v) || v < lo || v > hi) throw new Error(`${what}: a number from ${lo} to ${hi}`);
    return v;
  };
  try {
    const combos = patternList(fd.get("combos") as string | null);
    if (!combos.length) throw new Error("choose at least one combination");
    const on = (k: string) => fd.get(k) === "1";
    const settings = {
      id: 1, combos: combos.join(",") === PATTERN_KEYS.join(",") ? [] : combos, only_needed: on("only_needed"),
      step2: on("step2"), step2_max: num(fd.get("step2_max"), "step 2 addresses", 1, 20, 9), middle_names: on("middle_names"),
      step3: on("step3"), learn_format: on("learn_format"), learn_verified: on("learn_verified"), updated_at: new Date().toISOString(),
    };
    const names = fd.getAll("p_provider").map((v) => String(v).trim().slice(0, 60));
    const col = (k: string) => fd.getAll(k);
    const paces = names.map((provider, i) => provider && {
      provider,
      per_batch: num(col("p_per_batch")[i], `${provider}: addresses`, 1, 1000, null),
      wait_minutes: num(col("p_wait")[i], `${provider}: minutes`, 1, 1440, 15),
      silent_after: num(col("p_silent_after")[i], `${provider}: no answers`, 0, 100, 0),
      silent_pause_minutes: num(col("p_pause")[i], `${provider}: pause minutes`, 1, 1440, 30),
      updated_at: settings.updated_at,
    }).filter((r) => !!r);
    const supabase = await adminClient();
    const missing = (m: string) => /does not exist|schema cache|could not find/i.test(m);
    const r1 = await supabase.from("email_find_settings").update(settings).eq("id", 1);
    if (r1.error) throw new Error(!missing(r1.error.message) ? r1.error.message
      : `Run engine/sql/${r1.error.message.includes("step3") ? "people_find_9" : "people_find_8"}.sql first.`);
    if (paces.length) {
      const have = await supabase.from("email_pacing").select("provider");
      if (have.error) throw new Error(missing(have.error.message) ? "Run engine/sql/people_find_7.sql first." : have.error.message);
      const known = new Map(((have.data ?? []) as { provider: string }[]).map((r) => [r.provider.toLowerCase(), r.provider]));
      const rows = paces.map((r) => ({ ...r, provider: known.get(r.provider.toLowerCase()) ?? r.provider }));
      const r2 = await supabase.from("email_pacing").upsert(rows, { onConflict: "provider" });
      if (r2.error) throw new Error(r2.error.message);
    }
  } catch (e) {
    goPick(back, "err", `Could not save the settings: ${errText(e)}`);
  }
  goPick(back, "msg", "Settings saved.");
}

/** Company email formats > Find emails: the company's people without an address (the most senior first, at most
 *  `max`), with only the taught format and the ones next to it asked (lib/peopleEmail.ts rule taught). People
 *  searched with this same format in the last 30 days are left out, so each run takes the next ones. */
export async function findFormatEmails(fd: FormData): Promise<void> {
  const back = backOf(fd);
  const domain = domainOf(String(fd.get("domain") ?? ""));
  const max = EMAIL_MAX_CHOICES.includes(Number(fd.get("max"))) ? Number(fd.get("max")) : 5;
  let batch = 0;
  const got: Got = { started: 0, skipped: 0, failed: 0 };
  try {
    const supabase = await adminClient();
    const fmt = await supabase.from("email_formats").select("*").or(`domain.eq.${domain},mail_domain.eq.${domain}`).limit(20);
    const all_fmts = (fmt.data ?? []) as { pattern: string; active?: boolean; verified?: boolean }[];
    if (!all_fmts.length) goPick(back, "err", `No format is saved for ${domain}.`);
    const actives = all_fmts.filter((r) => r.active !== false).sort((a, b) => Number(!!b.verified) - Number(!!a.verified));
    if (!actives.length) goPick(back, "err", `Every format of ${domain} is turned off.`);
    const row = actives[0];   // the main format (verified first); planPerson also asks the others
    const { sel } = await formatPeople(supabase, domain);
    if (!sel) goPick(back, "err", `No company in our data has the website ${domain}.`);
    const [found, busy, done] = await Promise.all([
      sel.order("id").limit(2000),
      supabase.from("people_email_finds").select("person_id").eq("status", "checking").limit(2000),
      // searched with this same format before (its address is the taught one, t) in the last 30 days, with an answer
      // (one the mail server did not answer is searched again)
      supabase.from("people_email_finds").select("person_id").eq("rule", "taught").neq("result", "no_answer")
        .contains("cands", JSON.stringify([{ p: row.pattern, t: 1 }])).gte("created_at", new Date(Date.now() - 30 * 86_400_000).toISOString()).limit(2000),
    ]);
    if (found.error) throw new Error(found.error.message);
    const skip = new Set([...(busy.data ?? []), ...(done.data ?? [])].map((r) => (r as { person_id: number }).person_id));
    const all = (found.data ?? []) as unknown as EmailPerson[];
    const people = all.filter((p) => !skip.has(p.id))
      .sort((a, b) => (LEVEL_RANK[a.seniority] ?? 10) - (LEVEL_RANK[b.seniority] ?? 10) || a.id - b.id).slice(0, max);
    if (!people.length) {
      goPick(back, "err", all.length ? `Every person of ${domain} without an email was searched with this format already.` : `Nobody at ${domain} is without an email.`);
    }
    const label = `${people.length} ${people.length === 1 ? "person" : "people"} at ${domain} · format ${row.pattern}`;
    const { s: set } = await readFindSettings(supabase);       // only the format is asked; step 2 as in Settings
    batch = await runBatch(supabase, people, label, combosOf(set), true, set, got);
  } catch (e) {
    if (e && typeof e === "object" && "digest" in e) throw e;   // the redirects above
    goPick(back, "err", "Could not start the email search: " + errText(e), batch ? { eb: String(batch) } : {});
  }
  goPick(back, "msg", `Email search started: ${gotText(got)}.`, { eb: String(batch) });
}
