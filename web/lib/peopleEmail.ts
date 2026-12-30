// People finder > Find email: the plan for one person (server side only). The same guesses and order as the Email
// finder (lib/emailFinder.ts, lib/emailFinderData.ts), and then only what is needed is asked at the mail server:
//   skip              no address to guess (the domain takes no mail)
//   accept_all_known  the domain said yes to every address in the last 30 days: the mail server cannot tell, so it
//                     is not asked again; the best guess is saved (a public profile = 90)
//   profile           a public profile (Gravatar / PGP key) uses one of the guesses: only that address is asked
//   top               the domain's own pattern is known: only the 3 most likely addresses are asked
//   all               nothing known: every chosen combination is asked
// engine/people_find.py saves the answer on the person when the check is done (engine/sql/people_find_2.sql).
import type { SupabaseClient } from "@supabase/supabase-js";
import {
  candidates, domainGuess, domainWeights, guessScores, orderPatterns, patternExample, type Known,
} from "./emailFinder";
import { domainKnown, globalWeights, publicProfiles, type ProfileChecks } from "./emailFinderData";

/** one guessed address: e = address, p = pattern, s = chance (0..100) that it is theirs when the mail server cannot
 *  tell, via = a public profile uses it, a = 1 when it is asked at the mail server, t = 1 the domain's own pattern
 *  (it keeps its chance when others are refused; engine/people_find.py open_chances) */
export type Cand = { e: string; p: string; s: number; via?: string; a?: 1; t?: 1 };
export type Rule = "all" | "top" | "profile" | "accept_all_known" | "skip";
export type PersonPlan = {
  rule: Rule; cands: Cand[]; ask: string[]; guess: string; why: string; known: Known[]; profiles: ProfileChecks | null;
  detail: string;
};

/** how many addresses "top" asks */
export const TOP_ASK = 3;
/** a domain's accept-all answer is trusted this long */
const FACT_DAYS = 30;

type Facts = { acceptAll: boolean; noMail: boolean };

/** what earlier checks said about the domain (email_verify_items of the last 30 days) */
async function domainFacts(sb: SupabaseClient, domain: string): Promise<Facts> {
  const since = new Date(Date.now() - FACT_DAYS * 86_400_000).toISOString();
  const { data } = await sb.from("email_verify_items").select("smtp_result, reasons").eq("domain", domain)
    .gte("checked_at", since).limit(100);
  const rows = (data ?? []) as unknown as { smtp_result: string; reasons: string[] | null }[];
  const answered = rows.some((r) => ["accepted", "catch_all", "rejected"].includes(r.smtp_result));
  return {
    acceptAll: rows.some((r) => r.smtp_result === "catch_all"),
    noMail: !answered && rows.some((r) => (r.reasons ?? []).some((x) => x === "no_mx" || x === "domain_not_found")),
  };
}

/** per search: a domain's website and earlier answers are read once, however many of its people are searched */
export class DomainMemo {
  private known = new Map<string, ReturnType<typeof domainKnown>>();
  private facts = new Map<string, Promise<Facts>>();
  constructor(private sb: SupabaseClient) {}
  knownOf(d: string) {
    if (!this.known.has(d)) this.known.set(d, domainKnown(this.sb, d));
    return this.known.get(d)!;
  }
  factsOf(d: string) {
    if (!this.facts.has(d)) this.facts.set(d, domainFacts(this.sb, d));
    return this.facts.get(d)!;
  }
}

/** the guesses for one person, best first, and which of them the mail server is asked about */
export async function planPerson(sb: SupabaseClient, memo: DomainMemo, first: string, last: string, domain: string,
                                 keys: string[], neededOnly: boolean): Promise<PersonPlan> {
  const empty = { cands: [], ask: [], guess: "", why: "", known: [], profiles: null };
  const guesses = candidates(first, last, domain, keys);
  if (!guesses.length) {
    return { ...empty, rule: "skip", detail: last ? "no address can be made from this name" : "the chosen combinations all need a last name" };
  }
  const [global, dom, facts, { hits: pub, checks }] = await Promise.all([
    globalWeights(sb), memo.knownOf(domain), memo.factsOf(domain), publicProfiles(guesses.map((c) => c.email)),
  ]);
  if (facts.noMail) return { ...empty, rule: "skip", profiles: checks, detail: `${domain} takes no mail (no mail server)` };
  const fresh: Known[] = guesses.filter((c) => pub.has(c.email))
    .map((c) => ({ e: c.email, src: "public", p: c.pattern, via: pub.get(c.email) }));
  const known = [...fresh, ...dom.known.filter((k) => !pub.has(k.e))];
  const order = orderPatterns(domainWeights(known), global, keys);
  const list = candidates(first, last, domain, order);
  const patterns = list.map((c) => c.pattern);
  const chance = guessScores(patterns, known, global);
  // the domain's own pattern among these (the one guessScores gives its fixed chance to)
  const top = Object.entries(domainWeights(known)).filter(([p, v]) => v > 0 && patterns.includes(p)).sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
  const cands: Cand[] = list.map((c, i) => {
    const via = pub.get(c.email);
    if (via) return { e: c.email, p: c.pattern, s: 90, via };
    return c.pattern === top ? { e: c.email, p: c.pattern, s: chance[i] ?? 0, t: 1 } : { e: c.email, p: c.pattern, s: chance[i] ?? 0 };
  });
  const { guess, why } = domainGuess(known);
  let rule: Rule = "all";
  let ask = cands.map((c) => c.e);
  if (neededOnly) {
    if (facts.acceptAll) { rule = "accept_all_known"; ask = []; }
    else if (fresh.length) { rule = "profile"; ask = cands.filter((c) => c.via).map((c) => c.e); }
    else if (guess) { rule = "top"; ask = ask.slice(0, TOP_ASK); }
  }
  const asked = new Set(ask);
  for (const c of cands) if (asked.has(c.e)) c.a = 1;
  const site = dom.pages ? `no person's address on ${dom.pages} page${dom.pages === 1 ? "" : "s"} of its website`
                         : "its website could not be read";
  return { rule, cands, ask, guess, why: guess ? why : site, known: known.slice(0, 30), profiles: checks, detail: "" };
}

/** one line: how much was asked and why */
export function ruleText(rule: string, asked: number, total: number, guess = ""): string {
  switch (rule) {
    case "accept_all_known": return "none: this domain says yes to every address (seen in the last 30 days)";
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
