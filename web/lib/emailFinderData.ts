// Find email: what is known before the mail server is asked (server side only). Every read here is optional: before
// engine/sql/email_check_11.sql is run the finder / feedback tables are missing, and the search simply uses less.
import { createHash } from "node:crypto";
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  PATTERN_KEYS, candidates, cleanPattern, domainGuess, domainWeights, orderPatterns, patternOf, shapeOf, siteEmails, type Candidate,
  type Known, type SavedFormat,
} from "./emailFinder";

type Search = { job_id: number; domain: string; first_name: string; last_name: string; known?: Known[] | null };
type Mark = { email: string; pattern: string; outcome: "worked" | "bounced" | "cleared" };

const SEARCH_COLS = "job_id, domain, first_name, last_name";

/** the latest mark of each address (rows oldest first); "cleared" (Undo) = no mark */
export function latestMarks(rows: Mark[]): Mark[] {
  const by = new Map<string, Mark>();
  for (const r of rows) {
    if (r.outcome === "cleared") by.delete(r.email);
    else by.set(r.email, r);
  }
  return [...by.values()];
}

/** the addresses of these searches that the mail server confirmed, with their pattern */
async function confirmed(sb: SupabaseClient, searches: Search[]): Promise<{ e: string; p: string }[]> {
  if (!searches.length) return [];
  const { data } = await sb.from("email_verify_items").select("job_id, email")
    .in("job_id", searches.map((s) => s.job_id)).eq("status", "verified");
  const by = new Map(searches.map((s) => [s.job_id, s]));
  return ((data ?? []) as unknown as { job_id: number; email: string }[]).flatMap((r) => {
    const s = by.get(r.job_id);
    const p = s ? patternOf(r.email.split("@")[0], s.first_name, s.last_name) : "";
    return p ? [{ e: r.email, p }] : [];
  });
}

let memo: { at: number; w: Record<string, number> } | null = null;

/** how often each pattern is used: every company email we hold (read without knowing the person), plus every find
 *  the mail server confirmed and every address marked "worked" (exact, worth 3). Kept for an hour. */
export async function globalWeights(sb: SupabaseClient): Promise<Record<string, number>> {
  if (memo && Date.now() - memo.at < 3_600_000) return memo.w;
  const w: Record<string, number> = {};
  const add = (p: string, v: number) => { if (p) w[p] = (w[p] ?? 0) + v; };
  for (let from = 0; from < 30_000; from += 1000) {
    const { data, error } = await sb.from("email_checks").select("email").eq("is_current", true).eq("is_free", false)
      .in("kind", ["personal", "generic"]).order("id").range(from, from + 999);
    if (error || !data) break;
    for (const r of data as unknown as { email: string }[]) {
      const s = shapeOf(String(r.email ?? "").split("@")[0]);
      if (s) add(s.p, s.w);
    }
    if (data.length < 1000) break;
  }
  const [searches, marks] = await Promise.all([
    sb.from("email_finder_searches").select(SEARCH_COLS).order("job_id", { ascending: false }).limit(300),
    sb.from("email_finder_feedback").select("email, pattern, outcome").order("id").limit(5000),
  ]);
  for (const f of await confirmed(sb, (searches.data ?? []) as unknown as Search[])) add(f.p, 3);
  for (const m of latestMarks((marks.data ?? []) as unknown as Mark[])) if (m.outcome === "worked") add(m.pattern, 3);
  memo = { at: Date.now(), w };
  return w;
}

/** does a public profile exist for this exact address? (no email is sent)
 *    gravatar  the profile-picture service of WordPress: only the MD5 hash of the address is sent; 200 = an account
 *              exists, 404 = none (d=404)
 *    pgp       keys.openpgp.org: a published key for this address (the key owner confirmed it by email)
 *  -> per service: true = yes (200), false = none (404), null = no answer (timeout, rate limit, error) */
type Answer = boolean | null;
async function profileOf(email: string): Promise<{ gravatar: Answer; pgp: Answer }> {
  const ask = async (url: string): Promise<Answer> => {
    try {
      const r = await fetch(url, { signal: AbortSignal.timeout(6000), cache: "no-store", redirect: "follow" });
      return r.status === 200 ? true : r.status === 404 ? false : null;
    } catch {
      return null;
    }
  };
  const md5 = createHash("md5").update(email.trim().toLowerCase()).digest("hex");
  const [g, p] = await Promise.all([
    ask(`https://www.gravatar.com/avatar/${md5}?d=404&s=1`),
    ask(`https://keys.openpgp.org/vks/v1/by-email/${encodeURIComponent(email)}`),
  ]);
  return { gravatar: g, pgp: p };
}

/** what one service said about all the guesses (kept in email_finder_searches.profiles, email_check_13.sql) */
export type ProfileCheck = { asked: number; found: string[]; failed: number };
export type ProfileChecks = { gravatar: ProfileCheck; pgp: ProfileCheck };

/** public profiles of all the guesses at once -> hits: address -> "gravatar" | "pgp" | "gravatar+pgp", and what each
 *  service said (found, none, no answer) */
export async function publicProfiles(emails: string[]): Promise<{ hits: Map<string, string>; checks: ProfileChecks }> {
  const got = await Promise.all(emails.map(async (e) => [e, await profileOf(e)] as const));
  const sum = (k: "gravatar" | "pgp"): ProfileCheck => ({
    asked: emails.length,
    found: got.filter(([, r]) => r[k] === true).map(([e]) => e),
    failed: got.filter(([, r]) => r[k] === null).length,
  });
  const hits = new Map<string, string>();
  for (const [e, r] of got) {
    const via = [r.gravatar && "gravatar", r.pgp && "pgp"].filter(Boolean).join("+");
    if (via) hits.set(e, via);
  }
  return { hits, checks: { gravatar: sum("gravatar"), pgp: sum("pgp") } };
}

/** verified = an address in it is known to work (marked by hand) */
export type Format = { id?: number; pattern: string; mail_domain: string; verified: boolean };

/** the formats saved in Company email formats (turned-off ones left out), for Known rules (PatternBuilder) */
export async function savedFormats(sb: SupabaseClient): Promise<SavedFormat[]> {
  const { data, error } = await sb.from("email_formats").select("*").order("updated_at", { ascending: false }).limit(200);
  if (error) return [];
  return ((data ?? []) as unknown as (SavedFormat & { active?: boolean })[])
    .filter((r) => r.active !== false && cleanPattern(r.pattern))
    .map((r) => ({ pattern: cleanPattern(r.pattern), domain: r.domain, verified: !!r.verified }));
}

/** the company's address format taught by hand (engine/sql/people_find_4.sql email_formats); null = none taught, or
 *  the table is not there yet. domain = the website's domain or the addresses' domain. */
/** every active format saved for the domain (a company may use more than one: people_find_11.sql), verified first,
 *  then the most recently changed */
export async function domainFormats(sb: SupabaseClient, domain: string): Promise<Format[]> {
  if (!/^[a-z0-9.-]+$/.test(domain)) return [];
  // "*": before engine/sql/people_find_6.sql there is no verified / active column
  const { data } = await sb.from("email_formats").select("*")
    .or(`domain.eq.${domain},mail_domain.eq.${domain}`).limit(20);
  const out: Format[] = [];
  const seen = new Set<string>();
  for (const r of (data ?? []) as unknown as (Format & { active?: boolean; pattern: string })[]) {
    const p = cleanPattern(r.pattern);
    if (r.active === false || !p || seen.has(p)) continue;
    seen.add(p);
    out.push({ id: r.id, pattern: p, mail_domain: r.mail_domain ?? "", verified: !!r.verified });
  }
  return out.sort((a, b) => Number(b.verified) - Number(a.verified));
}

/** the company's main format (the first of domainFormats): verified if there is one */
export async function taughtFormat(sb: SupabaseClient, domain: string): Promise<Format | null> {
  return (await domainFormats(sb, domain))[0] ?? null;
}

/** the addresses known at the domain and what they show (taught format > feedback > public profiles > confirmed
 *  finds > website > our data) */
export async function domainKnown(sb: SupabaseClient, domain: string): Promise<{ known: Known[]; pages: number }> {
  const [db, searches, marks, site, taught] = await Promise.all([
    sb.from("email_checks").select("email").eq("domain", domain).eq("is_current", true).limit(300),
    sb.from("email_finder_searches").select(`${SEARCH_COLS}, known`).eq("domain", domain).limit(300),
    sb.from("email_finder_feedback").select("email, pattern, outcome").eq("domain", domain).order("id").limit(1000),
    siteEmails(domain),
    taughtFormat(sb, domain),
  ]);
  const known: Known[] = [];
  const seen = new Set<string>();
  const push = (k: Known) => { if (!seen.has(k.e)) { seen.add(k.e); if (k.p) known.push(k); } };
  if (taught) push({ e: `(taught format)@${domain}`, src: "taught", p: taught.pattern });
  for (const m of latestMarks((marks.data ?? []) as unknown as Mark[])) {
    push({ e: m.email, src: "feedback", p: m.pattern, bad: m.outcome === "bounced" });
  }
  const earlier = (searches.data ?? []) as unknown as Search[];
  for (const s of earlier) for (const k of s.known ?? []) if (k.src === "public") push(k);   // profiles found before
  for (const f of await confirmed(sb, earlier)) push({ e: f.e, src: "find", p: f.p });
  for (const e of site.emails) push({ e, src: "site", p: shapeOf(e.split("@")[0])?.p ?? "" });
  for (const r of (db.data ?? []) as unknown as { email: string }[]) {
    const e = String(r.email ?? "").toLowerCase();
    if (e) push({ e, src: "db", p: shapeOf(e.split("@")[0])?.p ?? "" });
  }
  return { known, pages: site.pages };
}

export type FindPlan = { list: Candidate[]; guess: string; why: string; known: Known[]; profiles: ProfileChecks };

/** the addresses to ask, best first, and the domain's pattern if one is known. keys = the patterns chosen on the
 *  form (default the 13 usual ones). */
export async function findPlan(sb: SupabaseClient, first: string, last: string, domain: string,
                               keys: string[] = PATTERN_KEYS): Promise<FindPlan> {
  const guesses = candidates(first, last, domain, keys);        // every chosen pattern: public profiles looked up now
  const [global, dom, { hits: pub, checks }] = await Promise.all([
    globalWeights(sb), domainKnown(sb, domain), publicProfiles(guesses.map((c) => c.email)),
  ]);
  const fresh: Known[] = guesses.filter((c) => pub.has(c.email))
    .map((c) => ({ e: c.email, src: "public", p: c.pattern, via: pub.get(c.email) }));
  const known = [...fresh, ...dom.known.filter((k) => !pub.has(k.e))];
  const order = orderPatterns(domainWeights(known), global, keys);
  const { guess, why } = domainGuess(known);
  const none = dom.pages ? `no person's address on ${dom.pages} page${dom.pages === 1 ? "" : "s"} of its website`
                         : "its website could not be read";
  return {
    list: candidates(first, last, domain, order), guess, why: guess ? why : none, known: known.slice(0, 30), profiles: checks,
  };
}
