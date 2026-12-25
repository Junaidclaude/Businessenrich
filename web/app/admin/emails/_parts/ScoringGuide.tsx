// "How it works" tab: every scoring step and rule in short (the same numbers as score() in engine/email_rules.py,
// rules v5: change both together).
import { STATUS_STYLE } from "@/lib/emailCheck";
import { DELIVERABLE_FROM, FREE_OFF_SITE_MAX, GOOD_FROM, NEAR_PENALTY, PARKED_MAX, UNPUBLISHED_MAX } from "@/lib/emailSteps";
import { card } from "./ui";

type Row = [string, string, string?];   // what | effect | tone: good / bad / info

const tone = (t?: string) =>
  t === "good" ? "text-emerald-700" : t === "bad" ? "text-red-700" : t === "warn" ? "text-amber-700" : "text-slate-600";

function Block({ title, sub, rows }: { title: string; sub?: string; rows: Row[] }) {
  return (
    <div className="rounded-lg border border-slate-200 p-3">
      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</div>
      {sub && <div className="mt-0.5 text-[11px] text-slate-500">{sub}</div>}
      <table className="mt-2 w-full text-[13px]">
        <tbody>
          {rows.map(([what, eff, t], i) => (
            <tr key={i} className="border-t border-slate-100 first:border-0 align-top">
              <td className="py-1 pr-3 text-slate-700">{what}</td>
              <td className={`whitespace-nowrap py-1 text-right font-medium tabular-nums ${tone(t)}`}>{eff}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const Badge = ({ s, children }: { s: string; children: React.ReactNode }) => (
  <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${STATUS_STYLE[s] ?? ""}`}>{children}</span>
);

export default function ScoringGuide() {
  const risky = DELIVERABLE_FROM - 1;
  return (
    <details open className={`${card} group p-4`}>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900">How an email is scored</h2>
        <span className="text-xs text-slate-500 group-open:hidden">show</span>
        <span className="hidden text-xs text-slate-500 group-open:inline">hide</span>
      </summary>

      <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-600">
        <span><Badge s="likely_good">Likely good</Badge> {GOOD_FROM}–99</span>
        <span><Badge s="deliverable_unverified">Deliverable</Badge> {DELIVERABLE_FROM}–{GOOD_FROM - 1}</span>
        <span><Badge s="risky">Risky</Badge> 0–{risky}</span>
        <span><Badge s="invalid">Invalid</Badge> a gate failed</span>
        <span><Badge s="unknown">Unknown</Badge> no DNS answer yet (asked again in 12 h)</span>
        <span><Badge s="suppressed">Do not contact</Badge> never email, never exported</span>
      </div>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <Block title="1. Gates (checked first, in this order)" sub="a failed gate = invalid; the score stops there" rows={[
          ["1 Format: not an email, file name, page text stuck on", "invalid", "bad"],
          ["2 Spelling: typo in the domain (gmial.com), fix suggested", "invalid", "bad"],
          ["2 Spelling: one letter off the website / gmail.com etc.", `−${NEAR_PENALTY}`, "bad"],
          ["3 Blocklist: throw-away / temp mail (12,700+ domain list), known tool / font address", "invalid", "bad"],
          ["3 Mailbox check API says disposable", "invalid", "bad"],
          ["4 Template: example@, your@, john.doe@", "invalid", "bad"],
          ["4 noreply@, donotreply@", "do not contact", "bad"],
          ["5 Domain does not exist", "invalid", "bad"],
          [`5 Parked / for-sale domain`, `risky (max ${PARKED_MAX})`, "warn"],
          ["5 No DNS answer (timeout)", "unknown", "info"],
          [`5 No DNS answer on 5 runs over 14+ days`, `risky (max ${risky})`, "warn"],
          ["6 Null MX, or no mail server at all", "invalid", "bad"],
          ["6 Mail server (MX) found", "+15", "good"],
          ["6 Only an A / AAAA address (typed email −5)", "−10", "bad"],
          ["7 Mailbox check: mailbox exists", "+15", "good"],
          ["7 Catch-all server (yes to every address; typed −10)", "−5, limits stay", "warn"],
          ["7 Mailbox rejected, or an email to it bounced hard", "invalid", "bad"],
          ["7 Mailbox check gave no clear answer", "no change", "info"],
        ]} />

        <div className="space-y-3">
          <Block title="2. Fits the company (one of these)" sub="company email starts at 40 · typed / uploaded email on its own starts at 50" rows={[
            ["Same domain as the company website", "+30", "good"],
            ["Company / website name in the email (part of it +10)", "+22", "good"],
            ["Free mail (gmail…) with the company name (part +10)", "+22", "good"],
            ["Free mail without the name · company has no website", "0", "info"],
            ["Some other domain", "−10", "bad"],
            ["+ first / last name of a person found on that site", "+15", "good"],
            ["+ branch / suburb name in the email", "+3", "good"],
          ]} />
          <Block title="3. Evidence (together at most +20)" rows={[
            ["Listing the company manages (Uberall, Birdeye…)", "+8", "good"],
            ["Found on its website · on the contact / about page", "+5 · +5", "good"],
            ["Facebook page · structured data (JSON-LD)", "+3 · +3", "good"],
            ["(the 5 above together at most +12)", "", "info"],
            ["Same email in 2 of Overture / Google / website (all 3: +15)", "+10", "good"],
          ]} />
          <Block title="4. Minus points" rows={[
            ["Looks random / auto-made (typed email −20)", "−15", "bad"],
            ["Same email on 3+ unrelated companies", "−50", "bad"],
            ["In “site by / designed by” text (web designer)", "−40", "bad"],
            ["Many listings on a domain that is not theirs", "−15", "bad"],
            ["Also used by 1 unrelated company", "−10", "bad"],
          ]} />
        </div>

        <Block title="5. Limits (applied last)" sub="the score is kept between 0 and 99" rows={[
          ["Free mail not found on the company's own website", `max ${FREE_OFF_SITE_MAX}`, "warn"],
          ["Typed / uploaded, no source shows it", `max ${UNPUBLISHED_MAX}`, "warn"],
          ["… both lifted when the mailbox check says the mailbox exists", "", "info"],
          ["Parked domain", `max ${PARKED_MAX}`, "warn"],
          ["Domain unreachable (no answer 5 runs / 14+ days)", `max ${risky}`, "warn"],
        ]} />

        <div className="space-y-3">
          <Block title="6. Do not contact (score 0, never exported)" rows={[
            ["No-reply address", "do not contact", "bad"],
            ["Unsubscribed · marked an email as spam", "do not contact", "bad"],
            ["On the do-not-contact list (email_event.py)", "do not contact", "bad"],
            ["Hard bounce", "invalid + do not contact", "bad"],
          ]} />
          <Block title="7. Shown, no points" rows={[
            ["Role address (info@, sales@, reception@): flagged, never rejected", "0", "info"],
            ["Free mail (gmail, outlook, bigpond…) on its own", "0", "info"],
          ]} />
        </div>
      </div>

      <p className="mt-3 text-xs text-slate-500">
        <b className="text-slate-700">Mailbox check API (QuickEmailVerification):</b> runs only after the free checks above,
        only for likely good + deliverable emails, best score first, at most 100 a day (the rest waits in a queue).
        Answers are kept 180 days (no clear answer: asked again after 7 days). Our own SMTP check is off.
      </p>
    </details>
  );
}
