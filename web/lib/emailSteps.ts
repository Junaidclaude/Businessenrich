// The steps every email goes through, and whether it passed each one (rules v6).
// Same rules as steps(), score() and match() in engine/email_rules.py: change both together.
// No imports, so it also runs in plain Node (to compare it with the engine).

export type StepKey =
  | "format" | "spelling" | "blocklist" | "domain" | "mail_server" | "smtp" | "mailbox" | "catch_all" | "looks_real"
  | "business" | "shared";
export type StepState = "pass" | "warn" | "fail" | "unknown" | "skip" | "off" | "wait";

export type StepDef = {
  key: StepKey; n: number; label: string; what: string;
  /** score = steps 1-8, each adds the points it proves; extra = no score points (a flag, the business match) */
  group: "score" | "extra";
  /** what the step adds, in short */
  pts: string;
  /** the reasons that make this step fail / warn (to list those emails) */
  fail: string[]; warn: string[];
};

/** what each test proves (POINTS in engine/email_rules.py): together 100 */
export const POINTS = { format: 5, spelling: 5, blocklist: 5, domain: 5, mail_server: 10, smtp: 10, mailbox: 50, catch_all: 10 } as const;
export const NO_MX_POINTS = 5;          // only an A / AAAA address: mail may still arrive
export const ACCEPT_ALL_POINTS = 10;    // "accepted" by a server that says yes to every address: proves little
/** an accept-all email's level, on top of ACCEPT_ALL_POINTS (CATCH_ALL_LEVELS in engine/email_rules.py) */
export const CATCH_ALL_LEVELS = { catch_all_likely_good: 15, catch_all_unsure: 0, catch_all_likely_bad: -10 } as const;
const LEVEL_TEXT: Record<keyof typeof CATCH_ALL_LEVELS, string> = {
  catch_all_likely_good: "likely real (published by the business, a person's name or a role address)",
  catch_all_unsure: "unsure (no sign either way)",
  catch_all_likely_bad: "likely not real (random-looking or a typo-like domain)",
};

/** A fail in 1–5 or 7 = invalid (the later steps are not reached); 6 and 8 only add points; 9 is a flag; 10–11 make
 *  the business match, which never changes the score */
export const STEPS: StepDef[] = [
  { key: "format", n: 1, label: "Format", group: "score", pts: "+5",
    what: "a real email address: name@domain.ending, not a file name or page text stuck to it",
    fail: ["bad_format", "file_name", "glued_text"], warn: [] },
  { key: "spelling", n: 2, label: "Spelling", group: "score", pts: "+5",
    what: "the domain is not misspelt (gmial.com, gmail.con = invalid; a fix is suggested, never made). One letter away from the company website's domain or a big provider (bigpnd.com) = a warning and 0 points",
    fail: ["typo_domain"], warn: ["near_site_domain", "near_provider_domain"] },
  { key: "blocklist", n: 3, label: "Blocklists", group: "score", pts: "+5",
    what: "not a throw-away service (12,700+ domains), a website-template address (example@, your@) or a known tool / web-host address. A no-reply address is not invalid: it is marked “do not contact”",
    fail: ["third_party_known", "disposable", "placeholder"], warn: [] },
  { key: "domain", n: 4, label: "Domain works", group: "score", pts: "+5",
    what: "the domain exists. A parked / for-sale domain = risky. No DNS answer is not a “no”: asked again after 12 hours; no answer on 5 runs over 14+ days = unreachable (risky)",
    fail: ["domain_not_found", "dns_broken"], warn: ["unreachable_domain", "parked_domain"] },
  { key: "mail_server", n: 5, label: "Mail server", group: "score", pts: "+10",
    what: "the domain takes email: an MX record (only an A / AAAA address = a warning and +5: mail may still arrive). A null MX or no mail server at all = invalid",
    fail: ["null_mx", "no_mail_server"], warn: ["no_mx", "parked_domain"] },
  { key: "smtp", n: 6, label: "Server answered", group: "score", pts: "+10",
    what: "our own mail server check (SMTP, no email is sent) reached the domain's mail server and it answered",
    fail: [], warn: [] },
  { key: "mailbox", n: 7, label: "Mailbox", group: "score", pts: "+50",
    what: "the mail server accepted this exact mailbox (a server that says yes to every address: +10 and risky). The server said it does not exist, or an email to it bounced hard = invalid",
    fail: ["mailbox_not_found", "hard_bounce"], warn: ["accept_all"] },
  { key: "catch_all", n: 8, label: "Not accept-all", group: "score", pts: "+10",
    what: "a made-up address on the same domain was refused, so the server's yes to this mailbox means something",
    fail: [], warn: ["accept_all"] },
  { key: "looks_real", n: 9, label: "Looks real", group: "extra", pts: "flag",
    what: "not a random or auto-made address (xk7qz9@): shown as a warning, no points lost",
    fail: [], warn: ["random_looking"] },
  { key: "business", n: 10, label: "Fits the company", group: "extra", pts: "match",
    what: "same domain as the website, or the company name / a person's name from its site in the email; free mail (gmail…) only counts fully when it is on the company's own website",
    fail: [], warn: ["free_not_on_site", "near_site_domain", "name_partial", "free_name_partial", "other_domain", "no_website", "free_email"] },
  { key: "shared", n: 11, label: "Not shared", group: "extra", pts: "match",
    what: "not the same address on unrelated companies (designer, agency, booking tool), and not a “site by …” web-designer credit",
    fail: ["third_party_shared", "footer_credit"], warn: ["shared_unrelated", "shared_other_domain"] },
];

const STEP_OF_HARD: Record<string, StepKey> = {
  bad_format: "format", file_name: "format", glued_text: "format", typo_domain: "spelling", third_party_known: "blocklist",
  disposable: "blocklist", placeholder: "blocklist", domain_not_found: "domain",
  null_mx: "mail_server", no_mail_server: "mail_server", mailbox_not_found: "mailbox", hard_bounce: "mailbox",
};
/** do not contact (status suppressed: no-reply, unsubscribed, complaint, do-not-contact list): every step is "not reached" */
export const SUPPRESS_EVENTS = ["unsubscribed", "complaint", "do_not_contact", "no_reply"];
const NEAR = ["near_site_domain", "near_provider_domain"];
export const BIZ_PASS = ["domain_match", "name_match", "site_name_match", "free_name_match", "named_match"];
export const BIZ_WARN = ["name_partial", "free_name_partial", "other_domain", "no_website", "free_email"];
/** reasons that mean our mail server check got an answer from the server */
const SMTP_TALKED = ["mailbox_ok", "accept_all", "smtp_unknown", "catch_all_unclear", "mailbox_not_found"];
/** ... and the ones that mean no answer about the mailbox (step 6 unknown: never invalid) */
const SMTP_NO_TALK = ["smtp_no_connect", "smtp_ip_blocked", "smtp_not_probed"];

function state(s: StepKey, r: Set<string>, business: boolean, hardLater: boolean): StepState {
  const has = (...k: string[]) => k.some((x) => r.has(x));
  switch (s) {
    case "spelling":
      return has(...NEAR) ? "warn" : "pass";   // a hard fail is handled in stepStates; a near-miss domain warns
    case "format": case "blocklist":
      return "pass";                     // these fail only as a hard fail (handled in stepStates)
    case "domain":
      return has("parked_domain", "unreachable_domain") ? "warn" : hardLater || has("mx_ok", "no_mx") ? "pass"
        : has("dns_broken") ? "fail" : has("dns_failed") ? "unknown" : "wait";
    case "mail_server":
      return has("parked_domain") ? "warn" : hardLater || has("mx_ok") ? "pass" : has("no_mx") ? "warn" : has("dns_broken") ? "skip"
        : has("dns_failed", "unreachable_domain") ? "unknown" : "wait";
    case "smtp":
      return has(...SMTP_TALKED) ? "pass" : has(...SMTP_NO_TALK) ? "unknown" : "off";
    case "mailbox":
      return has("mailbox_ok") ? "pass" : has("accept_all") ? "warn" : has("smtp_unknown", ...SMTP_NO_TALK) ? "unknown" : "off";
    case "catch_all":
      return has("catch_all_unclear") ? "unknown" : has("mailbox_ok") ? "pass" : has("accept_all") ? "warn" : "off";
    case "looks_real":
      return has("random_looking") ? "warn" : "pass";
    case "business":
      if (!business) return "off";
      return has("free_not_on_site", "near_site_domain") ? "warn" : has(...BIZ_PASS) ? "pass" : has(...BIZ_WARN) ? "warn" : "pass";
    case "shared":
      if (!business) return "off";
      return has("third_party_shared", "footer_credit") ? "fail" : has("shared_unrelated", "shared_other_domain") ? "warn" : "pass";
  }
}

/** pass / warn / fail ... of every step for one checked email. business = it was compared with a company.
 *  pending = not checked yet (every step waits). */
export function stepStates(reasons: string[] | null | undefined, business: boolean, pending = false): Record<StepKey, StepState> {
  const out = {} as Record<StepKey, StepState>;
  const list = reasons ?? [];
  if (pending) {
    for (const s of STEPS) out[s.key] = "wait";
    return out;
  }
  if (list.length && SUPPRESS_EVENTS.includes(list[0])) {   // suppressed: nothing is checked any more
    for (const s of STEPS) out[s.key] = "skip";
    return out;
  }
  const r = new Set(list);
  const at = list.length ? STEP_OF_HARD[list[0]] ?? "" : "";
  let reached = true;
  for (const s of STEPS) {
    if (!reached) out[s.key] = "skip";
    else if (s.key === at) { out[s.key] = "fail"; reached = false; }
    else out[s.key] = state(s.key, r, business, !!at);
  }
  return out;
}

export type StepTally = Partial<Record<StepKey, Partial<Record<StepState, number>>>>;

export function tally(rows: { reasons: string[] | null; business: boolean; pending?: boolean }[]): StepTally {
  const t: StepTally = {};
  for (const row of rows) {
    const st = stepStates(row.reasons, row.business, row.pending);
    for (const s of STEPS) {
      const m = (t[s.key] ??= {});
      m[st[s.key]] = (m[st[s.key]] ?? 0) + 1;
    }
  }
  return t;
}

export const STATE_TEXT: Record<StepState, string> = {
  pass: "passed", warn: "warning", fail: "failed", unknown: "no clear answer", skip: "not reached", off: "not tested", wait: "waiting",
};
export const STATE_ICON: Record<StepState, string> = { pass: "✓", warn: "!", fail: "✕", unknown: "?", skip: "–", off: "○", wait: "…" };
/** chip colours: status colours always come with the icon and the word */
export const STATE_STYLE: Record<StepState, string> = {
  pass: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  warn: "bg-amber-50 text-amber-800 ring-amber-200",
  fail: "bg-red-50 text-red-700 ring-red-200",
  unknown: "bg-slate-100 text-slate-600 ring-slate-300",
  skip: "bg-white text-slate-300 ring-slate-200",
  off: "bg-white text-slate-400 ring-slate-200",
  wait: "bg-blue-50 text-blue-600 ring-blue-200",
};
export const STATE_BAR: Record<StepState, string> = {
  pass: "bg-emerald-500", warn: "bg-amber-400", fail: "bg-red-500", unknown: "bg-slate-400", skip: "bg-slate-200", off: "bg-slate-100", wait: "bg-blue-300",
};
export const STATE_ORDER: StepState[] = ["pass", "warn", "fail", "unknown", "wait", "skip", "off"];

// ------------------------------------------------------------------------------------------------ the run's stages
// What the email checker is doing now, from the step text it writes (Run.update in engine/email_validate.py).
export type PhaseKey = "queue" | "read" | "rules" | "dns" | "mailbox" | "score" | "save";
export const PHASES: { key: PhaseKey; label: string; what: string }[] = [
  { key: "queue", label: "In line", what: "waiting for the email checker on your PC" },
  { key: "read", label: "Read", what: "read the emails (and their companies)" },
  { key: "rules", label: "Rules", what: "steps 1–3 and 9–11: format, spelling, blocklists, looks real, company match (no internet needed)" },
  { key: "dns", label: "Domain lookup", what: "steps 4–5: ask DNS whether each domain exists and has a mail server" },
  { key: "mailbox", label: "Mailbox", what: "steps 6–8: ask the domain's mail server about the exact address (our own check, no email sent; runs for checks started on this page)" },
  { key: "score", label: "Score", what: "add up the points (verified only when the mail server accepted the mailbox) and the business match" },
  { key: "save", label: "Save", what: "write the results to the database" },
];

/** index in PHASES of the stage this step text belongs to; PHASES.length = finished */
export function phaseOf(step: string | null | undefined, status: string): number {
  const s = (step ?? "").toLowerCase();
  if (status === "queued") return 0;
  if (status === "done") return PHASES.length;
  if (!s || s.startsWith("starting") || s.startsWith("reading") || s.startsWith("waiting")) return 1;
  if (s.startsWith("rules") || /^checking [\d,]+ emails/.test(s)) return 2;
  if (s.startsWith("dns")) return 3;
  if (s.startsWith("mailbox")) return 4;
  if (s.startsWith("scor") || /^checked [\d,]+ of/.test(s)) return 5;
  if (s.startsWith("saving")) return 6;
  return 1;
}

// ------------------------------------------------------------------------------------------------ how the numbers were made
// score() and match() of engine/email_rules.py (rules v6), rebuilt from the reasons. When the lines do not give the
// saved number, the email was checked with older rules.
export type ScoreLine = { label: string; pts: number | null; step?: StepKey; note?: string };
/** old = checked with older rules: the lines cannot be rebuilt, total = the saved number */
export type ScoreBreakdown = { lines: ScoreLine[]; total: number; old?: boolean };

export const SCORE_BANDS = "verified 80–100 · unverified up to 30";
export const MATCH_START = 55;          // a company's email starts here
export const MATCH_HIGH = 70;           // business match high 70+
export const MATCH_MEDIUM = 50;         // medium 50–69, low below
export const FREE_OFF_SITE_MAX = 69;    // free mail not on the company's own website: at most medium
export const NEAR_PENALTY = 25;         // one letter away from the company website's domain
export const MATCH_BANDS = `high ${MATCH_HIGH}+ · medium ${MATCH_MEDIUM}–${MATCH_HIGH - 1} · low below ${MATCH_MEDIUM}`;
const OLD_RULES = "Checked with older rules: check it again to see how this number is made";

const oldRules = (lines: ScoreLine[], total: number, saved?: number | null): ScoreBreakdown =>
  saved !== undefined && saved !== null && saved !== total ? { lines: [{ label: OLD_RULES, pts: null }], total: saved, old: true } : { lines, total };

/** the score: how sure we are that the mailbox exists (the same for a company's email and a typed one).
 *  saved = the score in the database */
export function scoreBreakdown(reasons: string[] | null | undefined, saved?: number | null): ScoreBreakdown {
  const list = reasons ?? [];
  const r = new Set(list);
  const has = (...k: string[]) => k.some((x) => r.has(x));
  if (list.length && SUPPRESS_EVENTS.includes(list[0]))
    return { lines: [{ label: ({ complaint: "Marked an email as spam", no_reply: "No-reply address", do_not_contact: "On the do-not-contact list" } as Record<string, string>)[list[0]] ?? "Unsubscribed", pts: 0, note: "do not contact" }], total: 0 };
  const hardStep = list.length ? STEP_OF_HARD[list[0]] : undefined;
  if (hardStep) {
    const def = STEPS.find((s) => s.key === hardStep)!;
    return oldRules([{ label: `${def.n}. ${def.label} failed: always invalid`, pts: 0, step: hardStep }], 0, saved);
  }
  const lines: ScoreLine[] = [];
  const add = (label: string, pts: number, step: StepKey) => lines.push({ label, pts, step });
  const note = (label: string, step: StepKey) => lines.push({ label, pts: null, step });
  add("1. Format: a real email address", POINTS.format, "format");
  if (has(...NEAR)) add(`2. Spelling: one letter away from ${has("near_site_domain") ? "the company website's domain" : "a big email provider"}, probably a typo`, 0, "spelling");
  else add("2. Spelling: no typo in the domain", POINTS.spelling, "spelling");
  add("3. Blocklists: not a throw-away, template or tool address", POINTS.blocklist, "blocklist");
  if (has("mx_ok", "no_mx")) {
    add("4. Domain exists", POINTS.domain, "domain");
    if (has("mx_ok")) add("5. Mail server (MX) found", POINTS.mail_server, "mail_server");
    else add("5. No MX record, only an A / AAAA address", NO_MX_POINTS, "mail_server");
  } else if (has("parked_domain")) note("4. Parked / for-sale domain: risky, no more points", "domain");
  else if (has("unreachable_domain")) note("4. No DNS answer on 5 runs over 14+ days: risky, no more points", "domain");
  else note("4. No DNS answer yet: no more points, “unknown” until it answers", "domain");
  if (has("mailbox_ok", "accept_all", "smtp_unknown", "catch_all_unclear")) add("6. The mail server answered our check", POINTS.smtp, "smtp");
  if (has("mailbox_ok")) {
    add("7. The mail server accepted this mailbox", POINTS.mailbox, "mailbox");
    if (has("catch_all_unclear")) note("8. The test with a made-up address gave no clear answer: no points", "catch_all");
    else add("8. A made-up address was refused: not accept-all", POINTS.catch_all, "catch_all");
  } else if (has("accept_all")) {
    add("7. Accepted, but the server says yes to every address: risky", ACCEPT_ALL_POINTS, "mailbox");
    const lv = (Object.keys(CATCH_ALL_LEVELS) as (keyof typeof CATCH_ALL_LEVELS)[]).find((k) => has(k));
    if (lv) add(`8. Accept-all level: ${LEVEL_TEXT[lv]}`, CATCH_ALL_LEVELS[lv], "catch_all");
  }
  else if (has("smtp_unknown")) note("7. The mail server gave no clear answer: asked again later", "mailbox");
  else if (has("smtp_no_connect")) note("6. Mail server did not answer: try again later", "smtp");
  else if (has("smtp_ip_blocked")) note("6. Mail server blocked our IP: mailbox not tested", "smtp");
  else if (has("smtp_not_probed")) note("6–8. Mailbox not tested: our checker did not ask this mail server", "smtp");
  else if (has("mx_ok", "no_mx")) note("6–8. Mailbox not tested (verify it on the Verify tab): it may not exist", "mailbox");
  return oldRules(lines, lines.reduce((a, l) => a + (l.pts ?? 0), 0), saved);
}

/** the business match of a company's email: how well it fits the company it was found on. rel = how its domain
 *  relates to the company website (email_checks.domain_rel: "other" changes one sharing rule); saved = match_score */
export function matchBreakdown(reasons: string[] | null | undefined, rel = "", saved?: number | null): ScoreBreakdown {
  const r = new Set(reasons ?? []);
  const has = (k: string) => r.has(k);
  const lines: ScoreLine[] = [];
  const add = (label: string, pts: number, step?: StepKey) => lines.push({ label, pts, step });
  add("Start: email of a company", MATCH_START);
  if (has("domain_match")) add("Same domain as the company website", 30, "business");
  else if (has("free_name_match")) add("Free email with the company name", 22, "business");
  else if (has("free_name_partial")) add("Free email with part of the company name", 10, "business");
  else if (has("free_email")) add("Free email without the company name (no points lost)", 0, "business");
  else if (has("name_match") || has("site_name_match")) add("Company / website name in the email", 22, "business");
  else if (has("name_partial")) add("Part of the company name in the email", 10, "business");
  else if (has("no_website")) add("Company has no website to compare", 0, "business");
  else if (has("other_domain")) add("Domain is not the company website", -10, "business");
  if (has("named_match")) add("A person's name from the company's site is in the email", 15, "business");
  if (has("branch_match")) add("Carries the branch / suburb name", 3, "business");
  const found = [has("official_listing") && ["company's own listing", 8], has("found_on_website") && ["company website", 5],
    has("facebook_page") && ["Facebook page", 3], has("contact_page") && ["contact / about page", 5],
    has("structured_data") && ["structured data (JSON-LD)", 3]].filter(Boolean) as [string, number][];
  const q = found.reduce((a, [, p]) => a + p, 0);
  const q12 = Math.min(q, 12);
  if (found.length) add(`Where it was found: ${found.map(([w]) => w).join(", ")}${q > 12 ? " (at most 12)" : ""}`, q12);
  const agree = has("all_sources_agree") ? 15 : has("sources_agree") ? 10 : 0;
  if (agree) {
    const pts = Math.min(agree, 20 - q12);
    add(`${agree === 15 ? "Same email in Overture, Google and the website" : "Same email in 2 of Overture / Google / the website"}${pts < agree ? " (evidence at most 20)" : ""}`, pts);
  }
  const otherDomain = rel === "other" || has("other_domain");
  let shared = 0;
  if (has("third_party_shared")) { shared = -50; add("Same email on 3+ unrelated companies", -50, "shared"); }
  else if (has("shared_unrelated")) { shared = otherDomain ? 0 : -10; add("Also used by an unrelated company" + (otherDomain ? " (its domain is not theirs: counted above)" : ""), shared, "shared"); }
  else if (has("shared_other_domain")) { shared = -15; add("Shared by many listings on another domain", -15, "shared"); }
  if (has("footer_credit")) {
    const extra = Math.min(shared, -40) - shared;
    add(extra ? "In a “site by / designed by” credit: −40 for sharing in all" : "Also in a “site by” credit (the worst sharing signal counts once)", extra, "shared");
  }
  if (has("near_site_domain")) add("Domain one letter away from the company website's: probably a typo", -NEAR_PENALTY, "spelling");
  const sum = lines.reduce((a, l) => a + (l.pts ?? 0), 0);
  let total = Math.max(0, Math.min(100, sum));
  if (total !== sum) lines.push({ label: `Kept between 0 and 100 (sum ${sum})`, pts: null });
  if (has("free_not_on_site") && total > FREE_OFF_SITE_MAX) {
    lines.push({ label: `Free email not on the company's own website: at most ${FREE_OFF_SITE_MAX}`, pts: null, step: "business", note: `${total} → ${FREE_OFF_SITE_MAX}` });
    total = FREE_OFF_SITE_MAX;
  }
  return oldRules(lines, total, saved);
}

/** high / medium / low of a match_score (business_match in the database) */
export const matchLabel = (pts: number) => (pts >= MATCH_HIGH ? "high" : pts >= MATCH_MEDIUM ? "medium" : "low");
