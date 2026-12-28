// Email check: words and colours for the results the engine saves (engine/email_validate.py, rules v6).
// The reason codes, their words and the main-reason lists are the same as in engine/email_rules.py: change both
// together. docs/email_check.md explains every status and rule.
//
// Rules v6: two numbers per email. score = how sure we are that the MAILBOX exists (points per test, see
// lib/emailSteps.ts); business match (high / medium / low, match_score 0-100) = how well the email fits the company it
// was found on. The status comes from the tests: only our own mail server check (SMTP) can make an email "verified".

export const EMAIL_STATUSES = ["verified", "unverified", "unknown", "risky", "invalid", "suppressed"] as const;
export type EmailStatus = (typeof EMAIL_STATUSES)[number];
/** statuses of rules v1-v5: still in old verify-job results (a re-check gives the new ones) */
export const OLD_STATUSES = ["likely_good", "deliverable_unverified", "valid"];

/** Companies filter ?es=...  (ok = verified or unverified: the domain takes mail; unchecked = has an email the engine
 *  has not checked yet) */
export const EMAIL_FILTERS = {
  verified: "Verified (mail server accepted the mailbox)",
  ok: "Verified or unverified (domain takes mail)",
  unverified: "Unverified (mailbox not tested)",
  risky: "Risky (accept-all, parked or unreachable domain)",
  unknown: "Unknown (no clear answer yet)",
  invalid: "Invalid",
  suppressed: "Do not contact (no-reply, unsubscribed, do-not-contact list)",
  unchecked: "Not checked yet",
} as const;
export type EmailFilter = keyof typeof EMAIL_FILTERS;
/** the "ok" filter: the domain takes mail (the old statuses only until everything is checked again) */
export const OK_STATUSES = ["verified", "unverified", "likely_good", "deliverable_unverified"];

/** Companies filter ?bm=...: the business match of the company's best email */
export const MATCH_FILTERS = {
  high: "High (70+)",
  medium: "Medium (50–69)",
  low: "Low (below 50)",
} as const;
export type MatchFilter = keyof typeof MATCH_FILTERS;
export const MATCH_TEXT: Record<string, string> = { high: "High match", medium: "Medium match", low: "Low match" };
export const MATCH_HELP: Record<string, string> = {
  high: "70+: the email clearly belongs to this company (its own domain, its name, or a person from its site)",
  medium: "50–69: some link to this company, little proof (a free-mail address only seen in listings stays here)",
  low: "below 50: probably not this company's own address (another company's domain, shared, a web designer's credit)",
};
/** business match chips: not status colours (the match never says whether the mailbox exists) */
export const MATCH_STYLE: Record<string, string> = {
  high: "bg-violet-50 text-violet-700 ring-violet-200",
  medium: "bg-slate-100 text-slate-700 ring-slate-200",
  low: "bg-orange-50 text-orange-800 ring-orange-200",
};

export const STATUS_TEXT: Record<string, string> = {
  verified: "Verified", unverified: "Unverified", risky: "Risky", invalid: "Invalid", unknown: "Unknown",
  suppressed: "Do not contact", none: "No email", pending: "Checking…", not_checked: "Not checked (stopped)",
  likely_good: "Likely good (old rules)", deliverable_unverified: "Deliverable (old rules)", valid: "Valid (old rules)",
};
/** short words for tight places (tiles, table cells) */
export const STATUS_SHORT: Record<string, string> = {
  verified: "Verified", unverified: "Unverified", risky: "Risky", invalid: "Invalid", unknown: "Unknown",
  suppressed: "Do not contact", none: "No email", pending: "Checking…", not_checked: "Not checked",
  likely_good: "Likely good (old)", deliverable_unverified: "Deliverable (old)", valid: "Valid (old)",
};
export const STATUS_HELP: Record<string, string> = {
  verified: "the domain's mail server accepted this exact mailbox (score 80–100)",
  unverified: "format, domain and mail server are fine, but the mailbox itself was not tested: it may not exist (score up to 30)",
  risky: "the mail server says yes to every address (accept-all), or the domain is parked / for sale or never answers",
  invalid: "do not use: a must-pass test failed",
  unknown: "no clear answer yet (DNS or the mail server): never 'invalid'",
  suppressed: "do not contact: a no-reply address, unsubscribed, marked an email as spam or on the do-not-contact list. Never email it (whatever the checks say)",
  likely_good: "checked with the old rules (before rules v6): check it again",
  deliverable_unverified: "checked with the old rules (before rules v6): check it again",
  valid: "checked with the old rules (before rules v2): check it again",
};
/** the honest note shown next to the results */
export const MAILBOX_NOTE = "Verified = a mail server said yes to this mailbox. Business match is a separate number.";
/** badge colours (status colours are only used for status, always with the word and icon next to them) */
export const STATUS_STYLE: Record<string, string> = {
  verified: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  unverified: "bg-sky-50 text-sky-800 ring-sky-200",
  risky: "bg-amber-50 text-amber-800 ring-amber-200",
  invalid: "bg-red-50 text-red-700 ring-red-200",
  suppressed: "bg-slate-800 text-white ring-slate-800",
  unknown: "bg-slate-100 text-slate-600 ring-slate-200",
  none: "bg-slate-100 text-slate-500 ring-slate-200",
  pending: "bg-blue-50 text-blue-700 ring-blue-200",
  not_checked: "bg-slate-100 text-slate-500 ring-slate-200",
  likely_good: "bg-sky-50 text-sky-800 ring-sky-200",           // old rules: never verified by a mail server
  deliverable_unverified: "bg-sky-50 text-sky-800 ring-sky-200",
  valid: "bg-sky-50 text-sky-800 ring-sky-200",
};
export const STATUS_ICON: Record<string, string> = {
  verified: "✓", unverified: "✉", risky: "!", invalid: "✕", unknown: "?", suppressed: "⊘", none: "–", pending: "…", not_checked: "–",
  likely_good: "✉", deliverable_unverified: "✉", valid: "✉",
};

export const REASON_TEXT: Record<string, string> = {
  // must-pass fails, do not contact, parked domain
  bad_format: "not a valid email address",
  file_name: "a file name, not an email (logo@2x.png)",
  glued_text: "page text stuck to the end of the address (name@site.com.auImportant): fix suggested",
  typo_domain: "typo in the domain: fix suggested, the email is not changed",
  third_party_known: "known third-party address (font maker, web host, tool)",
  disposable: "throw-away email service",
  placeholder: "placeholder from a website template (example@, your@)",
  no_reply: "no-reply address: do not contact",
  domain_not_found: "domain does not exist",
  null_mx: "domain says it takes no email",
  no_mail_server: "domain has no mail server",
  parked_domain: "parked / for-sale domain: risky (mail goes to a parking company)",
  do_not_contact: "on the do-not-contact list: never email it",
  dns_broken: "the domain's DNS is broken (its name servers fail): mail cannot arrive until it is fixed",
  mailbox_not_found: "mailbox does not exist (mail server said no)",
  hard_bounce: "an email to it bounced hard (mailbox does not exist): never use it",
  unsubscribed: "unsubscribed: never email it again",
  complaint: "marked an email as spam: never email it again",
  // business link
  domain_match: "same domain as the business website",
  name_match: "email carries the business name",
  name_partial: "email carries part of the business name",
  site_name_match: "email carries the business website's name",
  free_email: "free email (Gmail, Outlook, Bigpond...): shown, no points lost",
  free_name_match: "free email with the business name in it",
  free_name_partial: "free email with part of the business name",
  no_website: "business has no website to compare with",
  other_domain: "domain is not the business website",
  // evidence
  official_listing: "from a listing the business manages (Uberall, Birdeye, AllThePlaces)",
  found_on_website: "found on the business website",
  facebook_page: "from the business Facebook page",
  two_sources: "found by 2 or more sources",
  person_match: "matches a person at the business",
  named_match: "carries the first or last name of a person found on that site",
  sources_agree: "the same email in 2 of Overture / Google / the website",
  all_sources_agree: "the same email in Overture, Google and the website",
  contact_page: "found on the site's contact / about page",
  structured_data: "in the site's structured data (JSON-LD)",
  footer_credit: "in 'site by / designed by / powered by' text: the web designer's address",
  branch_match: "carries the branch / suburb name",
  random_looking: "looks random or auto-made: shown, no points lost",
  role: "role address (info@, admin@, reception@): shown, no points lost",
  // shared
  third_party_shared: "same email on 3+ unrelated businesses (designer, agency, booking tool)",
  shared_unrelated: "also used by an unrelated business",
  shared_other_domain: "shared by many listings on a domain that is not theirs",
  chain: "shared by branches of the same organisation",
  shared_owner: "also on other listings, but this business carries its name",
  // DNS / mailbox
  mx_ok: "domain has a mail server",
  no_mx: "domain has no mail server record (MX): mail may bounce",
  dns_not_checked: "domain not checked yet",
  dns_failed: "DNS gave no answer (timeout or server failure): not a 'no', asked again after 12 hours",
  unreachable_domain: "domain gave no DNS answer on 5 runs in a row over 14+ days: risky (never invalid), asked again every 30 days",
  mailbox_ok: "the mail server accepted this mailbox (our own check, no email sent)",
  accept_all: "mail server says yes to every address: the mailbox cannot be confirmed",
  catch_all_likely_good: "accept-all server, likely real: published by the business, a person's name or a role address",
  catch_all_unsure: "accept-all server, unsure: no sign either way",
  catch_all_likely_bad: "accept-all server, likely not real: random-looking or a typo-like domain",
  catch_all_unclear: "mailbox accepted; the test with a made-up address gave no clear answer",
  smtp_unknown: "mail server gave no clear answer (busy, greylisting or blocked us): asked again later",
  smtp_no_connect: "mail server did not answer: try again later",
  smtp_ip_blocked: "mail server blocked our IP: mailbox not tested",
  smtp_not_probed: "mailbox not tested: our checker did not ask this mail server (paused or not reachable)",
  fixed_format: "cleaned (spaces, mailto:, dots removed)",
  mailbox_not_checked: "the domain takes mail, but the mailbox itself was not tested: it may not exist",
  unpublished: "typed or uploaded, no source shows it (old rules)",
  free_not_on_site: "free email (gmail etc.) not found on the business's own website, only in listings: business match at most medium",
  near_site_domain: "domain is one letter away from the business website's domain: probably a typo (fix suggested)",
  near_provider_domain: "domain is one letter away from a big email provider (gmail.com, outlook.com...): probably a typo (fix suggested)",
};

/** good / bad / neutral, to colour a reason chip */
export const REASON_TONE: Record<string, "good" | "bad" | "info"> = {
  domain_match: "good", name_match: "good", site_name_match: "good", name_partial: "good", free_name_match: "good",
  free_name_partial: "good", named_match: "good", official_listing: "good", found_on_website: "good",
  facebook_page: "good", two_sources: "good", person_match: "good", sources_agree: "good", all_sources_agree: "good",
  contact_page: "good", structured_data: "good", branch_match: "good", mx_ok: "good", mailbox_ok: "good",
  shared_owner: "info", chain: "info", mailbox_not_checked: "info", free_email: "info", no_website: "info",
  role: "info", random_looking: "info", dns_not_checked: "info", unpublished: "info", fixed_format: "info",
  smtp_unknown: "info", smtp_no_connect: "info", catch_all_unclear: "info", smtp_ip_blocked: "info", smtp_not_probed: "info",
  catch_all_likely_good: "info", catch_all_unsure: "info", catch_all_likely_bad: "bad",
  bad_format: "bad", file_name: "bad", glued_text: "bad", typo_domain: "bad", third_party_known: "bad",
  disposable: "bad", placeholder: "bad", no_reply: "bad", domain_not_found: "bad", null_mx: "bad",
  no_mail_server: "bad", parked_domain: "bad", dns_broken: "bad", mailbox_not_found: "bad", other_domain: "bad",
  footer_credit: "bad", third_party_shared: "bad", shared_unrelated: "bad",
  shared_other_domain: "bad", no_mx: "bad", dns_failed: "bad", unreachable_domain: "bad", accept_all: "bad",
  free_not_on_site: "bad", hard_bounce: "bad", unsubscribed: "bad", complaint: "bad", do_not_contact: "bad", near_site_domain: "bad",
  near_provider_domain: "bad"
};
export const TONE_STYLE = { good: "bg-emerald-50 text-emerald-700", bad: "bg-red-50 text-red-700", info: "bg-slate-100 text-slate-600" };

// the same lists as HARD / DNC_REASONS / _WORST / _NEUTRAL / _GOOD / _FIRST in engine/email_rules.py
export const HARD = ["bad_format", "file_name", "glued_text", "typo_domain", "third_party_known", "disposable", "placeholder", "domain_not_found", "null_mx", "no_mail_server", "mailbox_not_found", "hard_bounce"];
const DNC = ["unsubscribed", "complaint", "do_not_contact", "no_reply"];
const WORST = ["do_not_contact", "unsubscribed", "complaint", "no_reply", "accept_all", "parked_domain", "third_party_shared", "footer_credit", "near_site_domain", "near_provider_domain", "unreachable_domain", "free_not_on_site", "dns_broken", "no_mx", "shared_unrelated", "shared_other_domain", "other_domain", "dns_failed", "dns_not_checked", "smtp_ip_blocked", "smtp_no_connect", "smtp_unknown", "smtp_not_probed", "random_looking", "unpublished", "no_website", "free_email", "role"];
const NEUTRAL = ["free_email", "no_website", "random_looking", "role"];
const GOOD = ["mailbox_ok", "domain_match", "name_match", "site_name_match", "free_name_match", "named_match", "all_sources_agree", "official_listing", "sources_agree", "contact_page", "found_on_website", "name_partial", "free_name_partial", "person_match", "two_sources", "structured_data", "facebook_page", "branch_match"];
const FIRST: Record<string, string[]> = {"verified": ["mailbox_ok"], "risky": ["catch_all_likely_bad", "catch_all_unsure", "catch_all_likely_good", "accept_all", "parked_domain", "unreachable_domain"], "unknown": ["dns_failed", "dns_not_checked", "smtp_ip_blocked", "smtp_no_connect", "smtp_unknown", "smtp_not_probed"]};

/** the one reason to show first (same rule as main_reason in engine/email_rules.py): the hard fail or the
 *  do-not-contact reason; verified: the mailbox; risky / unknown: why; unverified: a real minus, else (a company's
 *  email) its strongest fit to the company, else (an email on its own, business = false) "mailbox not checked" */
export function mainReason(reasons: string[] | null | undefined, status = "", business = true): string {
  const r = reasons ?? [];
  if (!r.length) return "";
  if (HARD.includes(r[0]) || DNC.includes(r[0])) return r[0];
  const first = (FIRST[status] ?? []).find((x) => r.includes(x));
  if (first) return first;
  const minus = WORST.find((w) => r.includes(w) && !NEUTRAL.includes(w));
  if (status === "unverified" || OLD_STATUSES.includes(status)) {
    if (minus) return minus;
    if (!business) return r.includes("mailbox_not_checked") ? "mailbox_not_checked" : r[0];
    return [...GOOD, ...NEUTRAL].find((g) => r.includes(g)) ?? r[0];
  }
  return minus ?? WORST.find((w) => r.includes(w)) ?? r[0];
}

export const reasonText = (code: string) => REASON_TEXT[code] ?? code.replace(/_/g, " ");

/** a mail server said this exact mailbox exists (only our own mailbox check gives the reason mailbox_ok) */
export const mailboxTested = (reasons: string[] | null | undefined) => (reasons ?? []).includes("mailbox_ok");
/** shown next to an OLD "likely good" status (rules v5 called an email likely good without testing the mailbox) */
export const MAILBOX_UNTESTED = "mailbox untested";
export const MAILBOX_UNTESTED_HELP = "format, domain and mail server are fine; no mail server has confirmed this exact mailbox yet";
/** an unknown email's score is only provisional: the answer that would move it is still missing */
export const PROVISIONAL = "provisional";
export const PROVISIONAL_HELP = "provisional: no clear answer yet (DNS or the mail server), so some points are missing; it changes when the answer comes";

export const SOURCE_TEXT: Record<string, string> = {
  meta: "Facebook page (Overture)", foursquare: "Foursquare (Overture)", alltheplaces: "AllThePlaces (Overture)",
  uberall: "Uberall (Overture)", birdeye: "Birdeye (Overture)", renderseo: "RenderSEO (Overture)", overture: "Overture",
  website_old: "business website (Google scraper)", website: "business website (crawler)",
};

// ------------------------------------------------------------------------------------------------ verify jobs
// email_verify_jobs (engine/sql/email_check_2.sql): a typed email, a pasted / uploaded list, or chosen companies.
export type VerifyJob = {
  id: number; kind: "emails" | "companies"; label: string; status: string; step: string; pairs_total: number;
  pairs_done: number; domains_total: number; domains_done: number; counts: Record<string, number | string>;
  error: string; stop_requested: boolean; created_at: string; started_at: string | null; finished_at: string | null;
  business_ids?: number[];
};
export type VerifyItem = {
  id: number; pos: number; email_raw: string; company: string; website: string; email: string; domain: string;
  status: string; score: number; reasons: string[]; kind: string; is_free: boolean; suggestion: string;
  dns_status: string; mx_provider: string; in_db: number; in_db_note: string; checked_at: string | null;
  match_score: number; business_match: string; smtp_result: string;     // rules v6 (engine/sql/email_check_9.sql)
};
export const JOB_SELECT = "id, kind, label, status, step, pairs_total, pairs_done, domains_total, domains_done, counts, error, " +
  "stop_requested, created_at, started_at, finished_at";
export const ITEM_SELECT = "id, pos, email_raw, company, website, email, domain, status, score, reasons, kind, is_free, suggestion, " +
  "dns_status, mx_provider, in_db, in_db_note, checked_at, match_score, business_match, smtp_result";
export const JOB_TEXT: Record<string, string> = { queued: "Waiting", running: "Running", done: "Done", failed: "Failed", stopped: "Stopped" };
export const JOB_STYLE: Record<string, string> = {
  queued: "bg-amber-50 text-amber-700 ring-amber-200", running: "bg-blue-50 text-blue-700 ring-blue-200",
  done: "bg-emerald-50 text-emerald-700 ring-emerald-200", failed: "bg-red-50 text-red-700 ring-red-200",
  stopped: "bg-slate-100 text-slate-600 ring-slate-200",
};
export const LIST_MAX = 5000;          // emails per pasted / uploaded list (same limit in email_verify_emails)
export const COMPANIES_MAX = 20000;    // companies per job (same limit in email_verify_companies)
export const CHECKER_ONLINE_SECONDS = 60;
