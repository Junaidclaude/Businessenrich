// People finder > Find email: the plan for one person (server side only). The same guesses and order as the Email
// finder (lib/emailFinder.ts, lib/emailFinderData.ts), and then only what is needed is asked at the mail server:
//   skip              no address to guess (the domain takes no mail), or the domain refused every address of
//                     DOMAIN_REFUSED people in the last 30 days and accepted none (it uses another format / domain;
//                     untick "only what is needed" to ask anyway)
//   accept_all_known  the domain said yes to every address in the last 30 days: the mail server cannot tell, so it
//                     is not asked again; the best guess is saved (a public profile = 90)
//   taught            the company's format was taught by hand (Teach the format): only that address is asked (and a
//                     public profile's), also when the domain refused people before (they were asked other formats).
//                     When the mail server refuses it, a second check asks the ones next to it (engine/people_find.py
//                     next_step): a code format's other codes (codeVariants: saps@ when sapo@ was taken), any other
//                     format's neighbours (nearPatterns: f.last@, first.l@ next to first.last@)
//   profile           a public profile (Gravatar / PGP key) uses one of the guesses: only that address is asked
//   top               the domain's own pattern is known: only the 3 most likely addresses are asked
//   all               nothing known: every chosen combination is asked
// engine/people_find.py saves the answer on the person when the check is done (engine/sql/people_find_2.sql).
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  candidates, codeVariants, makeLocal, middleOf, otherNames, domainOf, domainGuess, nearPatterns, domainWeights, guessScores, orderPatterns, patternExample, type Known,
} from "./emailFinder";
import { domainFormats, domainKnown, globalWeights, publicProfiles, type Format, type ProfileChecks } from "./emailFinderData";

/** one guessed address: e = address, p = pattern, s = chance (0..100) that it is theirs when the mail server cannot
 *  tell, via = a public profile uses it, a = 1 when it is asked at the mail server, t = 1 the domain's own pattern
 *  (it keeps its chance when others are refused; engine/people_find.py open_chances), v = 1 next to the taught format
 *  (asked in a second check if the taught one is refused), r = 1 refused in an earlier check, u = 1 asked in the third check (engine/people_find.py next_step) */
export type Cand = { e: string; p: string; s: number; via?: string; a?: 1; t?: 1; v?: 1; r?: 1; u?: 1 };
export type Rule = "all" | "top" | "taught" | "profile" | "accept_all_known" | "skip";
/** domain = the domain the addresses are at (a taught format may name another one than the website's) */
export type PersonPlan = {
  rule: Rule; cands: Cand[]; ask: string[]; guess: string; why: string; known: Known[]; profiles: ProfileChecks | null;
  detail: string; domain: string;
};

/** the chance of a taught code format's usual address (sapo@) when the mail server did not answer */
const CODE_GUESS = 50;
/** the same for a taught format not marked verified */
const TAUGHT_GUESS = 70;
const SECOND_FORMAT = 50;   // an extra format saved for the domain, not the main one
/** how many addresses "top" asks */
export const TOP_ASK = 3;
/** a domain's accept-all answer is trusted this long */
const FACT_DAYS = 30;
/** a domain that refused every address of this many people (and accepted none) is not asked again (as
 *  engine/people_find.py DOMAIN_REFUSED stops the waiting checks of its other people) */
export const DOMAIN_REFUSED = 3;

type Facts = { acceptAll: boolean; noMail: boolean; refusedPeople: number };

/** what earlier checks said about the domain (email_verify_items of the last 30 days) */
async function domainFacts(sb: SupabaseClient, domain: string): Promise<Facts> {
  const since = new Date(Date.now() - FACT_DAYS * 86_400_000).toISOString();
  const { data } = await sb.from("email_verify_items").select("smtp_result, reasons").eq("domain", domain)
    .gte("checked_at", since).limit(100);
  const rows = (data ?? []) as unknown as { smtp_result: string; reasons: string[] | null }[];
  const answered = rows.some((r) => ["accepted", "catch_all", "rejected"].includes(r.smtp_result));
  // people of this domain whose every asked address was refused, when no address of it was ever accepted
  const [yes, refused] = await Promise.all([
    sb.from("email_verify_items").select("id", { head: true, count: "exact" }).eq("domain", domain)
      .in("smtp_result", ["accepted", "catch_all"]).gte("checked_at", since),
    sb.from("people_email_finds").select("person_id").eq("domain", domain).eq("status", "done").eq("result", "not_found")
      .gte("done_at", since).limit(200),
  ]);
  const refusedPeople = (yes.count ?? 0) > 0 ? 0
    : new Set(((refused.data ?? []) as { person_id: number }[]).map((r) => r.person_id)).size;
  return {
    acceptAll: rows.some((r) => r.smtp_result === "catch_all"),
    noMail: !answered && rows.some((r) => (r.reasons ?? []).some((x) => x === "no_mx" || x === "domain_not_found")),
    refusedPeople,
  };
}

/** per search: a domain's website and earlier answers are read once, however many of its people are searched */
export class DomainMemo {
  private known = new Map<string, ReturnType<typeof domainKnown>>();
  private facts = new Map<string, Promise<Facts>>();
  private formats = new Map<string, Promise<Format[]>>();
  constructor(private sb: SupabaseClient) {}
  formatsOf(d: string) {
    if (!this.formats.has(d)) this.formats.set(d, domainFormats(this.sb, d));
    return this.formats.get(d)!;
  }
  knownOf(d: string) {
    if (!this.known.has(d)) this.known.set(d, domainKnown(this.sb, d));
    return this.known.get(d)!;
  }
  factsOf(d: string) {
    if (!this.facts.has(d)) this.facts.set(d, domainFacts(this.sb, d));
    return this.facts.get(d)!;
  }
}

/** the second check of a taught format (Find email > Settings): the person's full name (its middle parts), on / off,
 *  how many addresses at most, the middle parts on / off */
export type StepTwo = { full?: string; step2?: boolean; step2Max?: number; middle?: boolean };

/** the guesses for one person, best first, and which of them the mail server is asked about */
export async function planPerson(sb: SupabaseClient, memo: DomainMemo, first: string, last: string, site: string,
                                 chosen: string[], neededOnly: boolean, opt: StepTwo = {}): Promise<PersonPlan> {
  const { full = "", step2 = true, step2Max = 9, middle = true } = opt;
  const fmts = await memo.formatsOf(site);
  const fmt = fmts[0] ?? null;                                 // the main format (verified first); others are also asked
  const domain = fmt?.mail_domain || site;
  const near = fmt ? nearPatterns(fmt.pattern) : [];
  const keys = fmts.length ? [...new Set([...fmts.map((f) => f.pattern), ...near, ...chosen])] : chosen;
  const empty = { cands: [], ask: [], guess: "", why: "", known: [], profiles: null, domain };
  const x = { m: middleOf(full, first, last) };              // formats with the middle name (first.m.last)
  const guesses = candidates(first, last, domain, keys, x);
  if (!guesses.length) {
    return { ...empty, rule: "skip", detail: last ? "no address can be made from this name" : "the chosen combinations all need a last name" };
  }
  const [global, dom, facts, { hits: pub, checks }] = await Promise.all([
    globalWeights(sb), memo.knownOf(domain), memo.factsOf(domain), publicProfiles(guesses.map((c) => c.email)),
  ]);
  if (facts.noMail) return { ...empty, rule: "skip", profiles: checks, detail: `${domain} takes no mail (no mail server)` };
  if (neededOnly && facts.refusedPeople >= DOMAIN_REFUSED && !pub.size && !fmt) {
    return { ...empty, rule: "skip", profiles: checks,
             detail: `not asked: ${domain} refused every address of ${facts.refusedPeople} people in the last 30 days (the company may use another address format or domain)` };
  }
  const fresh: Known[] = guesses.filter((c) => pub.has(c.email))
    .map((c) => ({ e: c.email, src: "public", p: c.pattern, via: pub.get(c.email) }));
  const known = [...fresh, ...dom.known.filter((k) => !pub.has(k.e))];
  const order = orderPatterns(domainWeights(known), global, keys);
  const list = candidates(first, last, domain, order, x);
  const patterns = list.map((c) => c.pattern);
  const chance = guessScores(patterns, known, global);
  // the domain's own pattern among these (the one guessScores gives its fixed chance to)
  const top = fmt && patterns.includes(fmt.pattern) ? fmt.pattern
    : Object.entries(domainWeights(known)).filter(([p, v]) => v > 0 && patterns.includes(p)).sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
  const cands: Cand[] = list.map((c, i) => {
    const via = pub.get(c.email);
    if (via) return { e: c.email, p: c.pattern, s: 90, via };
    return c.pattern === top ? { e: c.email, p: c.pattern, s: chance[i] ?? 0, t: 1 } : { e: c.email, p: c.pattern, s: chance[i] ?? 0 };
  });
  // the address each saved format makes for this person (the main one is t; the others are asked too). Matched on the
  // pattern, so the case and accents match candidates() (which lower-cases the name; makeLocal keeps its own case).
  const fmtPatterns = new Set(fmts.map((f) => f.pattern));
  const taughtAddrs = new Set(cands.filter((c) => fmtPatterns.has(c.p)).map((c) => c.e));
  for (const c of cands) if (taughtAddrs.has(c.e) && !c.t && !c.via && c.s < SECOND_FORMAT) c.s = SECOND_FORMAT;
  if (fmt && top === fmt.pattern) {
    const have = new Set(cands.map((c) => c.e));
    // the taught format with the middle parts of the name first (Sam Jo Lee Porter: lee, jo), then the
    // code's other letters
    const more = !step2 ? [] : [...new Set([
      ...(middle ? otherNames(full, first, last).map(([f, l]) => makeLocal(fmt.pattern, f, l)).filter(Boolean) : []),
      ...codeVariants(fmt.pattern, first, last),
    ])].map((x) => `${x}@${domain}`).filter((e) => !have.has(e));
    if (step2) for (const c of cands) if (near.includes(c.p) && !c.t) c.v = 1;  // asked with the taught one
    // unanswered, the taught address is a fair guess: a code is often given with other letters (two people with the
    // same letters), and a format not marked verified may be wrong
    const usual = cands.find((c) => c.t);
    if (usual && !usual.via) usual.s = Math.min(usual.s, more.length ? CODE_GUESS : fmt.verified ? 90 : TAUGHT_GUESS);
    cands.splice(cands.findIndex((c) => c.t) + 1, 0, ...more.map((e): Cand => ({ e, p: fmt.pattern, s: 0, v: 1 })));
    let n = 0;                                    // at most step2Max in the second check (Settings), the likeliest first
    for (const c of cands) if (c.v && ++n > step2Max) delete c.v;
    const extra = new Set(more);                  // the extra ones over that number are not kept at all
    for (let i = cands.length - 1; i >= 0; i--) if (extra.has(cands[i].e) && !cands[i].v) cands.splice(i, 1);
  }
  const { guess, why } = domainGuess(known);
  let rule: Rule = "all";
  let ask = cands.map((c) => c.e);
  if (neededOnly) {
    if (facts.acceptAll) { rule = "accept_all_known"; ask = []; }
    // the taught address first; the ones next to it (v) only if it is refused: engine/people_find.py next_step
    else if (fmt && top === fmt.pattern) { rule = "taught"; ask = cands.filter((c) => c.t || c.via || taughtAddrs.has(c.e)).map((c) => c.e); }
    else if (fresh.length) { rule = "profile"; ask = cands.filter((c) => c.via).map((c) => c.e); }
    else if (guess) { rule = "top"; ask = ask.slice(0, TOP_ASK); }
  }
  const asked = new Set(ask);
  for (const c of cands) if (asked.has(c.e)) c.a = 1;
  const none = dom.pages ? `no person's address on ${dom.pages} page${dom.pages === 1 ? "" : "s"} of its website`
                         : "its website could not be read";
  return { rule, cands, ask, guess, why: guess ? why : none, known: known.slice(0, 30), profiles: checks, detail: "", domain };
}

/** one line: how much was asked and why */
export function ruleText(rule: string, asked: number, total: number, guess = ""): string {
  switch (rule) {
    case "accept_all_known": return "none: this domain says yes to every address (seen in the last 30 days)";
    case "taught": return `${asked} of ${total}: the format taught for this company${guess ? ` (${patternExample(guess)})` : ""}`;
    case "profile": return `${asked} of ${total}: a public profile uses ${asked === 1 ? "this address" : "these addresses"}`;
    case "top": return `${asked} of ${total}: the domain's pattern is known${guess ? ` (${patternExample(guess)})` : ""}`;
    case "skip": return "nothing";
    default: return `all ${total}`;
  }
}

/** the answers, as shown */
export const RESULT: Record<string, { text: string; tone: string }> = {
  worked: { text: "worked", tone: "bg-emerald-100 text-emerald-800" },
  verified: { text: "verified", tone: "bg-emerald-100 text-emerald-800" },
  profile: { text: "public profile", tone: "bg-emerald-50 text-emerald-700" },
  accept_all: { text: "best guess (accept-all)", tone: "bg-amber-50 text-amber-800" },
  no_answer: { text: "best guess (no answer)", tone: "bg-amber-50 text-amber-800" },
  not_found: { text: "not found", tone: "bg-slate-100 text-slate-600" },
};

/** levels for the form: which seniorities each choice takes ('' = any) */
export const LEVELS: { key: string; label: string; take: string[] }[] = [
  { key: "", label: "Any level", take: [] },
  { key: "dm", label: "Decision makers (owner, founder, C-level, partner, director)", take: ["founder", "owner", "c_suite", "partner", "director"] },
  { key: "mgr", label: "Managers and up", take: ["founder", "owner", "c_suite", "partner", "director", "head", "manager"] },
];
export const LEVEL_RANK: Record<string, number> = {
  founder: 0, owner: 1, c_suite: 2, partner: 3, director: 4, head: 5, manager: 6, senior: 7, entry: 8, staff: 9, unknown: 10,
};
/** people per search: each one is a search at the mail server (at most 50 can wait at once) */
export const EMAIL_MAX_CHOICES = [1, 3, 5, 10, 25];
/** a person searched this recently is skipped (unless the box is unticked) */
export const RECENT_DAYS = 30;

/** the people of a company (by its website domain) who have no address, or only an unanswered best guess */
export async function formatPeople(sb: SupabaseClient, domain: string) {
  const host = domain.replace(/[%_,()]/g, "");
  const { data: biz, error } = await sb.from("businesses").select("id, website_url").ilike("website_url", `%${host}%`).limit(200);
  if (error) throw new Error(error.message);
  const ids = ((biz ?? []) as { id: number; website_url: string | null }[])
    .filter((b) => domainOf(b.website_url ?? "") === domain).map((b) => b.id);
  if (!ids.length) return { ids, sel: null };
  const sel = sb.from("people").select("id, name, first_name, last_name, seniority, b:businesses!inner(website_url)")
    .in("business_id", ids).eq("is_person", true).is("duplicate_of", null).neq("first_name", "")
    .or("email.is.null,email_status.eq.no_answer");
  return { ids, sel };
}
