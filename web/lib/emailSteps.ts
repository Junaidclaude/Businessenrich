// The steps every email goes through, and whether it passed each one.
// Same rules as steps() in engine/email_rules.py: change both together (a test compares them).
// No imports, so it also runs in plain Node for that test.

export type StepKey =
  | "format" | "spelling" | "blocklist" | "template" | "domain" | "mail_server" | "mailbox" | "looks_real" | "business" | "shared";
export type StepState = "pass" | "warn" | "fail" | "unknown" | "skip" | "off" | "wait";

export type StepDef = {
  key: StepKey; n: number; label: string; what: string; group: "gate" | "score";
  /** the reasons that make this step fail / warn (to list those emails) */
  fail: string[]; warn: string[];
};

/** 1–7 must pass (a fail = invalid, the later steps are not reached); 8–10 only add or take away points */
export const STEPS: StepDef[] = [
  { key: "format", n: 1, label: "Format", group: "gate", what: "a real email address: name@domain.ending, not a file name or page text stuck to it",
    fail: ["bad_format", "file_name", "glued_text"], warn: [] },
  { key: "spelling", n: 2, label: "Spelling", group: "gate", what: "the domain is not misspelt (gmial.com, gmail.con): a fix is suggested, never made. One letter away from the company website's domain or a big provider (bigpnd.com) = a warning, −25",
    fail: ["typo_domain"], warn: ["near_site_domain", "near_provider_domain"] },
  { key: "blocklist", n: 3, label: "Blocklists", group: "gate", what: "not a throw-away service (mailinator) or a known tool / web-host address",
    fail: ["third_party_known", "disposable"], warn: [] },
  { key: "template", n: 4, label: "Not a template", group: "gate", what: "not a website-template address (example@, your@). A no-reply address (noreply@) is not invalid: it is marked “do not contact”",
    fail: ["placeholder"], warn: [] },
  { key: "domain", n: 5, label: "Domain works", group: "gate",
    what: "the domain exists. A parked / for-sale domain = a warning (risky, at most 49). No DNS answer is not a “no”: asked again after 12 hours; no answer on 5 runs over 14+ days = unreachable (risky)",
    fail: ["domain_not_found", "dns_broken"], warn: ["unreachable_domain", "parked_domain"] },
  { key: "mail_server", n: 6, label: "Mail server", group: "gate",
    what: "the domain takes email: an MX record (only an A / AAAA address = a warning, mail may still arrive)",
    fail: ["null_mx", "no_mail_server"], warn: ["no_mx", "parked_domain"] },
  { key: "mailbox", n: 7, label: "Mailbox", group: "gate", what: "the mailbox exists: checked by the QuickEmailVerification API for the best emails (100 a day, the rest waits in a queue). Catch-all server = a warning. An email to it that bounced hard = failed",
    fail: ["mailbox_not_found", "hard_bounce"], warn: ["accept_all"] },
  { key: "looks_real", n: 8, label: "Looks real", group: "score", what: "not a random or auto-made address (xk7qz9@)",
    fail: [], warn: ["random_looking"] },
  { key: "business", n: 9, label: "Fits the company", group: "score",
    what: "same domain as the website, or the company name / a person's name from its site in the email; free mail (gmail…) only counts fully when it is on the company's own website",
    fail: [], warn: ["free_not_on_site", "near_site_domain", "name_partial", "free_name_partial", "other_domain", "no_website", "free_email"] },
  { key: "shared", n: 10, label: "Not shared", group: "score",
    what: "not the same address on unrelated companies (designer, agency, booking tool), and not a “site by …” web-designer credit",
    fail: ["third_party_shared", "footer_credit"], warn: ["shared_unrelated", "shared_other_domain"] },
];

const STEP_OF_HARD: Record<string, StepKey> = {
  bad_format: "format", file_name: "format", glued_text: "format", typo_domain: "spelling", third_party_known: "blocklist",
  disposable: "blocklist", placeholder: "template", domain_not_found: "domain",
  null_mx: "mail_server", no_mail_server: "mail_server", mailbox_not_found: "mailbox", hard_bounce: "mailbox",
};
/** do not contact (status suppressed: no-reply, unsubscribed, complaint, do-not-contact list): every step is "not reached" */
export const SUPPRESS_EVENTS = ["unsubscribed", "complaint", "do_not_contact", "no_reply"];
const NEAR = ["near_site_domain", "near_provider_domain"];
export const NEAR_PENALTY = 25;
export const BIZ_PASS = ["domain_match", "name_match", "site_name_match", "free_name_match", "named_match"];
export const BIZ_WARN = ["name_partial", "free_name_partial", "other_domain", "no_website", "free_email"];

function state(s: StepKey, r: Set<string>, business: boolean, hardLater: boolean): StepState {
  const has = (...k: string[]) => k.some((x) => r.has(x));
  switch (s) {
    case "spelling":
      return has(...NEAR) ? "warn" : "pass";   // a hard fail is handled in stepStates; a near-miss domain warns
    case "format": case "blocklist": case "template":
      return "pass";                     // these fail only as a hard fail (handled in stepStates)
    case "domain":
      return has("parked_domain") ? "warn" : hardLater || has("mx_ok", "no_mx") ? "pass" : has("dns_broken") ? "fail" : has("unreachable_domain") ? "warn"
        : has("dns_failed") ? "unknown" : "wait";
    case "mail_server":
      return has("parked_domain") ? "warn" : hardLater || has("mx_ok") ? "pass" : has("no_mx") ? "warn" : has("dns_broken") ? "skip"
        : has("dns_failed", "unreachable_domain") ? "unknown" : "wait";
    case "mailbox":
      return has("mailbox_ok") ? "pass" : has("accept_all") ? "warn" : has("smtp_unknown") ? "unknown" : "off";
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
  pass: "passed", warn: "warning", fail: "failed", unknown: "lookup failed", skip: "not reached", off: "not tested", wait: "waiting",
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
  { key: "rules", label: "Rules", what: "steps 1–4 and 8–10: format, spelling, blocklists, templates, company match (no internet needed)" },
  { key: "dns", label: "Domain lookup", what: "steps 5–6: ask DNS whether each domain exists and has a mail server" },
  { key: "mailbox", label: "Mailbox", what: "step 7: ask the mail server about the exact address (off: port 25 is closed)" },
  { key: "score", label: "Score", what: "add up the points: likely good 70+, deliverable 50–69, risky below 50 (invalid = a must-pass step failed)" },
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

// ------------------------------------------------------------------------------------------------ how the score was made
// The points of score() in engine/email_rules.py (rules v4), rebuilt from the reasons (a test checks that the lines
// add up to the saved score for every email in the database).
export type ScoreLine = { label: string; pts: number | null; step?: StepKey; note?: string };
/** old = checked with the old rules (before rules v2): the lines cannot be rebuilt, total = the saved score */
export type ScoreBreakdown = { lines: ScoreLine[]; total: number; old?: boolean };

/** hard fails found online (DNS, mail server, a hard bounce) score 2; the offline ones 0 */
const DNS_HARD = ["domain_not_found", "null_mx", "no_mail_server", "mailbox_not_found", "hard_bounce"];
export const GOOD_FROM = 70;            // likely good 70+
export const DELIVERABLE_FROM = 50;     // deliverable, not verified 50–69; risky below
export const UNPUBLISHED_MAX = 69;      // typed / uploaded and no source shows it
export const FREE_OFF_SITE_MAX = 69;    // free mail not on the company's own website
export const PARKED_MAX = 49;           // parked / for-sale domain: risky
export const SCORE_BANDS = "likely good 70+, deliverable 50–69, risky below 50";

/** rel = how the email's domain relates to the company website (email_checks.domain_rel): "other" changes one rule.
 *  saved = the score in the database: if the rebuilt lines do not give it, it was made with the old rules */
export function scoreBreakdown(reasons: string[] | null | undefined, business: boolean, rel = "", saved?: number): ScoreBreakdown {
  const list = reasons ?? [];
  const r = new Set(list);
  const has = (k: string) => r.has(k);
  if (list.length && SUPPRESS_EVENTS.includes(list[0]))
    return { lines: [{ label: ({ complaint: "Marked an email as spam", no_reply: "No-reply address", do_not_contact: "On the do-not-contact list" } as Record<string, string>)[list[0]] ?? "Unsubscribed", pts: 0, note: "do not contact" }], total: 0 };
  const hardStep = list.length ? STEP_OF_HARD[list[0]] : undefined;
  if (hardStep) {
    const def = STEPS.find((s) => s.key === hardStep)!;
    const pts = DNS_HARD.includes(list[0]) ? 2 : 0;
    return { lines: [{ label: `${def.n}. ${def.label} failed: always invalid`, pts, step: hardStep }], total: pts };
  }
  const lines: ScoreLine[] = [];
  const add = (label: string, pts: number, step?: StepKey) => lines.push({ label, pts, step });
  if (business) {
    add("Start: email of a company", 40);
    if (has("domain_match")) add("9. Same domain as the company website", 30, "business");
    else if (has("free_name_match")) add("9. Free email with the company name", 22, "business");
    else if (has("free_name_partial")) add("9. Free email with part of the company name", 10, "business");
    else if (has("free_email")) add("9. Free email without the company name (no points lost)", 0, "business");
    else if (has("name_match") || has("site_name_match")) add("9. Company name in the email", 22, "business");
    else if (has("name_partial")) add("9. Part of the company name in the email", 10, "business");
    else if (has("no_website")) add("9. Company has no website to compare", 0, "business");
    else if (has("other_domain")) add("9. Domain is not the company website", -10, "business");
    if (has("named_match")) add("9. A person's name from the company's site is in the email", 15, "business");
    if (has("branch_match")) add("Carries the branch / suburb name", 3);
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
    if (has("random_looking")) add("8. Looks random", -15, "looks_real");
    const otherDomain = rel === "other" || has("other_domain");
    let shared = 0;
    if (has("third_party_shared")) { shared = -50; add("10. Same email on 3+ unrelated companies", -50, "shared"); }
    else if (has("shared_unrelated")) { shared = otherDomain ? 0 : -10; add("10. Also used by an unrelated company" + (otherDomain ? " (its domain is not theirs: counted in step 9)" : ""), shared, "shared"); }
    else if (has("shared_other_domain")) { shared = -15; add("10. Shared by many listings on another domain", -15, "shared"); }
    if (has("footer_credit")) {
      const extra = Math.min(shared, -40) - shared;
      add(extra ? "10. In a “site by / designed by” credit: −40 for sharing in all" : "10. Also in a “site by” credit (the worst sharing signal counts once)", extra, "shared");
    }
    if (has("mx_ok")) add("6. Mail server found", 15, "mail_server");
    else if (has("no_mx")) add("6. No mail server record (MX), only an A / AAAA address", -10, "mail_server");
    if (has("mailbox_ok")) add("7. Mail server confirmed the mailbox", 15, "mailbox");
    else if (has("accept_all")) add("7. Mail server says yes to every address", -5, "mailbox");
  } else {
    add("Start: email on its own", 50);
    if (has("random_looking")) add("8. Looks random", -20, "looks_real");
    if (has("mx_ok")) add("6. Mail server found", 15, "mail_server");
    else if (has("no_mx")) add("6. No mail server record (MX), only an A / AAAA address", -5, "mail_server");
    if (has("mailbox_ok")) add("7. Mail server confirmed the mailbox", 15, "mailbox");
    else if (has("accept_all")) add("7. Mail server says yes to every address", -10, "mailbox");
  }
  if (has("near_site_domain")) add("2. Domain one letter away from the company website's: probably a typo", -NEAR_PENALTY, "spelling");
  else if (has("near_provider_domain")) add("2. Domain one letter away from a big email provider: probably a typo", -NEAR_PENALTY, "spelling");
  const sum = lines.reduce((a, l) => a + (l.pts ?? 0), 0);
  let total = Math.max(0, Math.min(99, sum));
  if (total !== sum) lines.push({ label: `Kept between 0 and 99 (sum ${sum})`, pts: null });
  const cap = (max: number, label: string, step?: StepKey) => {
    if (total > max) { lines.push({ label, pts: null, step, note: `${total} → ${max}` }); total = max; }
  };
  if (has("free_not_on_site")) cap(FREE_OFF_SITE_MAX, `9. Free email not on the company's own website: at most ${FREE_OFF_SITE_MAX}`, "business");
  if (has("unreachable_domain")) cap(DELIVERABLE_FROM - 1, `5. No DNS answer on 5 runs over 14+ days: at most ${DELIVERABLE_FROM - 1} (risky)`, "domain");
  if (has("parked_domain")) cap(PARKED_MAX, `5. Parked / for-sale domain: at most ${PARKED_MAX} (risky)`, "domain");
  if (has("unpublished")) cap(UNPUBLISHED_MAX, `Typed or uploaded, no source shows it: at most ${UNPUBLISHED_MAX}`);
  if (has("dns_failed") || has("dns_not_checked"))
    lines.push({ label: "5. No DNS answer yet: no points either way, “unknown” until it answers", pts: null, step: "domain" });
  if (saved !== undefined && saved !== null && saved !== total)
    return { lines: [{ label: "Checked with the old rules (before rules v2): check it again to see how the new score is made", pts: null }], total: saved, old: true };
  return { lines, total };
}
