"use server";

// Buttons of Admin > Email check (and "Validate emails" on Companies). They run as the LOGGED-IN USER (publishable key
// + login cookie): the database functions refuse anyone who is not an admin. The checking itself runs on the PC
// (engine/email_validate.py --serve, started by the worker); the website only adds a job and shows its progress.
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { isAdmin } from "@/lib/admin";
import { applyFilters } from "@/lib/companiesQuery";
import { dbFilters, dbSelect } from "@/lib/emailDb";
import { COMPANIES_MAX, LIST_MAX } from "@/lib/emailCheck";

async function adminClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) throw new Error("not logged in");
  if (!(await isAdmin(supabase))) throw new Error("no access: you are not in the admins table");
  return supabase;
}

/** only back to our own pages (never an outside address) */
function backTo(v: FormDataEntryValue | null, fallback = "/admin/emails") {
  const b = String(v ?? "");
  return /^\/(admin\/emails|companies)(\/|\?|$)/.test(b) ? b : fallback;
}

function go(url: string, kind: "msg" | "err", text: string, extra: Record<string, string> = {}): never {
  revalidatePath("/admin/emails");
  const u = new URL(url, "http://x");
  for (const k of ["msg", "err"]) u.searchParams.delete(k);
  for (const [k, v] of Object.entries(extra)) u.searchParams.set(k, v);
  // Companies only shows ?msg= (red when it starts with "Could not"), Admin > Email check shows ?msg= and ?err=
  if (text) u.searchParams.set(u.pathname.startsWith("/companies") ? "msg" : kind, text.slice(0, 300));
  redirect(u.pathname + u.search);
}

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const EMAIL_LIKE = /^[^\s@]{1,64}@[^\s@]{1,255}$/;

/** Verify one typed email (optionally with its company / website, then the business rules are used too). */
export async function verifyOne(fd: FormData): Promise<void> {
  const email = String(fd.get("email") ?? "").trim().slice(0, 320);
  const company = String(fd.get("company") ?? "").trim().slice(0, 200);
  const website = String(fd.get("website") ?? "").trim().slice(0, 300);
  const back = "/admin/emails?tab=verify";
  if (!email.includes("@")) go(back, "err", "Type an email address (it needs an @).");
  let id = 0;
  try {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("email_verify_emails", {
      p_label: email, p_rows: [{ e: email, c: company, w: website }],
    });
    if (error) throw new Error(error.message);
    id = Number(data);
  } catch (e) {
    go(back, "err", "Could not start the check: " + errText(e));
  }
  go(back, "msg", "", { job: String(id) });
}

/** Verify a pasted / uploaded list: rows = JSON [{e, c, w}] made by the bulk form in the browser. */
export async function verifyList(fd: FormData): Promise<void> {
  const back = "/admin/emails?tab=verify";
  let rows: { e: string; c: string; w: string }[] = [];
  try {
    const raw = JSON.parse(String(fd.get("rows") ?? "[]"));
    if (!Array.isArray(raw)) throw new Error("not a list");
    rows = raw.map((r) => ({
      e: String(r?.e ?? "").trim().slice(0, 320), c: String(r?.c ?? "").trim().slice(0, 200), w: String(r?.w ?? "").trim().slice(0, 300),
    })).filter((r) => EMAIL_LIKE.test(r.e));
  } catch {
    go(back, "err", "The list could not be read. Paste one email per line, or upload a CSV file.");
  }
  if (!rows.length) go(back, "err", "No email found in the list.");
  if (rows.length > LIST_MAX) go(back, "err", `At most ${LIST_MAX.toLocaleString()} emails per list (this one has ${rows.length.toLocaleString()}).`);
  const name = String(fd.get("name") ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
  const label = name || `List of ${rows.length.toLocaleString()} emails`;
  let id = 0;
  try {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("email_verify_emails", { p_label: label, p_rows: rows });
    if (error) throw new Error(error.message);
    id = Number(data);
  } catch (e) {
    go(back, "err", "Could not start the check: " + errText(e));
  }
  go(back, "msg", `“${label}”: ${rows.length.toLocaleString()} emails are being checked.`, { job: String(id) });
}

/**
 * Validate the emails of companies: mode "selected" = the ticked rows, "all" = every company matching the filters,
 * "unchecked" = only those whose email was never checked. Used by Admin > Email check > Database emails and by
 * the "Validate emails" button on Companies (selected rows).
 */
export async function validateCompanies(fd: FormData): Promise<void> {
  const mode = String(fd.get("mode") ?? "selected");
  const back = backTo(fd.get("back"));
  let msg = "";
  let id = 0;
  try {
    const supabase = await adminClient();
    let ids = [...new Set(fd.getAll("ids").map((v) => Number(v)).filter((n) => Number.isInteger(n) && n > 0))];
    let label = String(fd.get("label") ?? "").replace(/\s+/g, " ").trim().slice(0, 100);
    if (mode === "all" || mode === "unchecked") {
      const sp = Object.fromEntries(new URLSearchParams(String(fd.get("query") ?? "")));
      const f = dbFilters(sp);
      if (mode === "unchecked") f.es = "unchecked";
      ids = [];
      for (let from = 0; from < COMPANIES_MAX; from += 1000) {
        const res = await applyFilters(supabase.from("businesses").select(dbSelect(f, true)), f)
          .order("id").range(from, Math.min(from + 999, COMPANIES_MAX - 1));
        if (res.error) throw new Error(res.error.message);
        const got = ((res.data ?? []) as unknown as { id: number }[]).map((r) => r.id);
        ids.push(...got);
        if (got.length < 1000) break;
      }
      if (mode === "unchecked") label = (label ? label + " · " : "") + "not checked yet";
    } else if (!label) {
      label = `${ids.length.toLocaleString()} chosen compan${ids.length === 1 ? "y" : "ies"}`;
    }
    if (!ids.length) throw new Error(mode === "selected" ? "tick some companies first" : "no company matches");
    if (ids.length > COMPANIES_MAX) ids = ids.slice(0, COMPANIES_MAX);
    const { data, error } = await supabase.rpc("email_verify_companies", { p_label: label || "Companies", p_ids: ids });
    if (error) throw new Error(error.message);
    id = Number(data);
    msg = `Checking the emails of ${ids.length.toLocaleString()} compan${ids.length === 1 ? "y" : "ies"} (job #${id}). ` +
          `Results show here when it is done${ids.length >= COMPANIES_MAX ? ` (stopped at ${COMPANIES_MAX.toLocaleString()})` : ""}.`;
  } catch (e) {
    go(back, "err", "Could not start the check: " + errText(e));
  }
  go(back, "msg", msg, back.startsWith("/admin/emails") ? { job: String(id) } : {});
}

/** Stop / cancel a verify job (what is checked so far stays). */
export async function stopVerifyJob(fd: FormData): Promise<void> {
  const id = Number(fd.get("id"));
  const back = backTo(fd.get("back"));
  if (!Number.isInteger(id) || id <= 0) go(back, "err", "unknown job");
  let res = "";
  try {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("email_verify_stop", { p_id: id });
    if (error) throw new Error(error.message);
    res = String(data);
  } catch (e) {
    go(back, "err", "Could not stop: " + errText(e));
  }
  go(back, "msg", res === "stopping" ? `Job #${id} stops in a few seconds; what it checked so far is kept.`
    : res === "stopped" ? `Job #${id} was cancelled before it started.` : `Job #${id} is not running.`);
}

/** Full check of the whole database: "new & changed" (mode new) or "everything again" (mode all). */
export async function requestEmailCheck(fd: FormData): Promise<void> {
  const mode = String(fd.get("mode")) === "all" ? "all" : "new";
  const lv = String(fd.get("level") ?? "");
  const level = ["offline", "dns", "smtp"].includes(lv) ? lv : "dns";
  const back = backTo(fd.get("back"), "/admin/emails?tab=overview");
  let id = 0;
  try {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("email_check_request", { p_mode: mode, p_level: level });
    if (error) throw new Error(error.message);
    id = Number(data);
  } catch (e) {
    go(back, "err", errText(e));
  }
  // the How it works tab follows this check (?run=c<id>)
  go(back, "msg", `Full check #${id} is waiting for the email checker on your PC (it starts with python engine/worker.py).`,
    back.includes("tab=steps") ? { run: `c${id}` } : {});
}

export async function stopEmailCheck(fd: FormData): Promise<void> {
  const id = Number(fd.get("id"));
  const back = backTo(fd.get("back"), "/admin/emails?tab=overview");
  if (!Number.isInteger(id) || id <= 0) go(back, "err", "unknown check");
  let res = "";
  try {
    const supabase = await adminClient();
    const { data, error } = await supabase.rpc("email_check_stop", { p_id: id });
    if (error) throw new Error(error.message);
    res = String(data);
  } catch (e) {
    go(back, "err", errText(e));
  }
  go(back, "msg", res === "stopping" ? `Check #${id} stops in a few seconds; what it checked so far is saved.`
    : res === "stopped" ? `Check #${id} was cancelled before it started.` : `Check #${id} is not running.`);
}
