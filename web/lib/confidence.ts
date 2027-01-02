// Find email: the one confidence verdict for an address, shown Hunter-style (a coloured badge + a %). It is derived
// from the result the mail server / the evidence gave (people_email_finds.result, or people.email_status) and the
// score (engine/people_find.py best_email) — nothing is recomputed or stored here. The score already blends the
// signals: an address the mail server accepted (and refused a made-up one for) scores highest; a public profile or the
// company's verified format scores high; on an accept-all (catch-all) domain the mail server cannot confirm, so the
// score comes from the format and the pattern, and the verdict says so.
export type Tier = "verified" | "published" | "likely" | "probable" | "risky" | "guess" | "none";

export type Verdict = { tier: Tier; label: string; pct: number; tone: string; dot: string };

const STYLE: Record<Tier, { label: string; tone: string; dot: string }> = {
  verified:  { label: "Verified",   tone: "bg-emerald-100 text-emerald-800", dot: "bg-emerald-500" },
  published: { label: "Published",  tone: "bg-emerald-50 text-emerald-700",  dot: "bg-emerald-400" },
  likely:    { label: "Likely",     tone: "bg-teal-100 text-teal-800",       dot: "bg-teal-500" },
  probable:  { label: "Probable",   tone: "bg-amber-100 text-amber-800",     dot: "bg-amber-500" },
  risky:     { label: "Risky",      tone: "bg-amber-50 text-amber-700",      dot: "bg-amber-400" },
  guess:     { label: "Best guess", tone: "bg-slate-100 text-slate-600",     dot: "bg-slate-400" },
  none:      { label: "Not found",  tone: "bg-rose-50 text-rose-700",         dot: "bg-rose-400" },
};

/** the verdict for a result (people_email_finds.result / people.email_status) and its score (0..100) */
export function verdictOf(status: string, score: number): Verdict {
  const mk = (tier: Tier, pct = score): Verdict => ({ tier, pct, ...STYLE[tier] });
  switch (status) {
    case "worked":
    case "verified":   return mk("verified");
    case "profile":    return mk("published");
    case "accept_all": return mk(score >= 80 ? "likely" : score >= 50 ? "probable" : "risky");
    case "no_answer":  return mk(score >= 80 ? "likely" : score > 0 ? "guess" : "none");
    case "not_found":  return mk("none", 0);
    case "":           return mk("none", 0);
    default:           return mk(score >= 80 ? "likely" : score > 0 ? "guess" : "none");
  }
}

/** one line saying what the verdict rests on (the catch-all basis included); caseKey = result / email_status */
export function verdictBasis(status: string, acceptAll = false): string {
  switch (status) {
    case "worked":     return "a reply came from it, or it was marked as worked";
    case "verified":   return "the mail server accepted it and refused a made-up address";
    case "profile":    return "a public profile (Gravatar / a PGP key) uses this exact address";
    case "accept_all": return "accept-all domain — the mail server says yes to every address, so it can't be confirmed; the confidence is from the company's format and pattern";
    case "no_answer":  return acceptAll
      ? "accept-all domain and no clear answer — the most likely address"
      : "the mail server gave no clear answer — the most likely address";
    case "not_found":  return "every likely address was refused";
    default:           return "";
  }
}
