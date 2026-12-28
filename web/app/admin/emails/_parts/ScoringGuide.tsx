// "How it works" tab: every test, its points and the business match in short (the same numbers as score() and
// match() in engine/email_rules.py, rules v6: change both together).
import { MATCH_STYLE, STATUS_STYLE } from "@/lib/emailCheck";
import {
  ACCEPT_ALL_POINTS, CATCH_ALL_LEVELS, FREE_OFF_SITE_MAX, MATCH_HIGH, MATCH_MEDIUM, MATCH_START, NEAR_PENALTY, NO_MX_POINTS, POINTS,
} from "@/lib/emailSteps";
import { card } from "./ui";

type Row = [string, string, string?];   // what | effect | tone: good / bad / warn / info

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

const Badge = ({ s, children, match = false }: { s: string; children: React.ReactNode; match?: boolean }) => (
  <span className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ${(match ? MATCH_STYLE : STATUS_STYLE)[s] ?? ""}`}>{children}</span>
);

export default function ScoringGuide() {
  const dnsMax = POINTS.format + POINTS.spelling + POINTS.blocklist + POINTS.domain + POINTS.mail_server;
  return (
    <details open className={`${card} group p-4`}>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-900">How an email is checked</h2>
        <span className="text-xs text-slate-500 group-open:hidden">show</span>
        <span className="hidden text-xs text-slate-500 group-open:inline">hide</span>
      </summary>

      <p className="mt-2 text-xs text-slate-600">
        Two numbers per email. <b className="text-slate-800">Score</b> = how sure we are that the mailbox exists: each test
        adds only what it proves. <b className="text-slate-800">Business match</b> = how well the email fits the company it
        was found on. They never mix: a good fit does not make a mailbox real, and a real mailbox can belong to someone else.
      </p>

      <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-600">
        <span><Badge s="verified">Verified</Badge> the mail server accepted the mailbox (80–100)</span>
        <span><Badge s="unverified">Unverified</Badge> domain takes mail, mailbox not tested (up to {dnsMax})</span>
        <span><Badge s="risky">Risky</Badge> accept-all server, parked or unreachable domain</span>
        <span><Badge s="unknown">Unknown</Badge> no clear answer yet (asked again)</span>
        <span><Badge s="invalid">Invalid</Badge> a must-pass test failed (score 0)</span>
        <span><Badge s="suppressed">Do not contact</Badge> never email, never exported</span>
      </div>

      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <Block title="1. Score: does the mailbox exist? (in this order)" sub={`the points add up to 100 · DNS alone reaches at most ${dnsMax}, so it is never called verified`} rows={[
          ["1 Format: a real address (not a file name, no page text stuck on)", `+${POINTS.format}`, "good"],
          ["2 Spelling: no typo in the domain", `+${POINTS.spelling}`, "good"],
          ["2 … one letter off the website / gmail.com etc.: a warning, fix suggested", "0", "warn"],
          ["3 Blocklists: not throw-away (12,700+ domains), template (example@) or tool", `+${POINTS.blocklist}`, "good"],
          ["4 Domain exists", `+${POINTS.domain}`, "good"],
          [`5 Mail server (MX) found · only an A / AAAA address +${NO_MX_POINTS}`, `+${POINTS.mail_server}`, "good"],
          ["6 The mail server answered our check (SMTP, no email sent)", `+${POINTS.smtp}`, "good"],
          [`7 The mail server accepted this mailbox · accept-all server +${ACCEPT_ALL_POINTS}`, `+${POINTS.mailbox}`, "good"],
          ["8 A made-up address on the same domain was refused", `+${POINTS.catch_all}`, "good"],
        ]} />

        <Block title="2. Must pass: a fail = invalid, score 0" rows={[
          ["1 Not an email, a file name (logo@2x.png), page text stuck on", "invalid", "bad"],
          ["2 Typo in the domain (gmial.com, gmail.con): fix suggested, never made", "invalid", "bad"],
          ["3 Throw-away service, template address, known tool / font address", "invalid", "bad"],
          ["4 Domain does not exist", "invalid", "bad"],
          ["5 Null MX, or no mail server at all", "invalid", "bad"],
          ["7 The mail server said the mailbox does not exist · a hard bounce", "invalid", "bad"],
          ["4 Parked / for-sale domain · no DNS answer on 5 runs over 14+ days", "risky", "warn"],
          ["7 The server says yes to every address (accept-all)", "risky", "warn"],
          [`… accept-all, likely real: on its own website / contact page, 2+ sources, a person's name, or info@ / sales@ +${CATCH_ALL_LEVELS.catch_all_likely_good}`, "risky", "warn"],
          ["… accept-all, unsure: no sign either way +0", "risky", "warn"],
          [`… accept-all, likely not real: random-looking (not published) or a typo-like domain ${CATCH_ALL_LEVELS.catch_all_likely_bad}`, "risky", "warn"],
          ["4 No DNS answer yet · 6–7 the mail server gave no clear answer or could not be reached", "unknown", "info"],
        ]} />

        <div className="space-y-3">
          <Block title="3. Business match: fits the company? (one of these)" sub={`a company's email starts at ${MATCH_START} · high ${MATCH_HIGH}+ · medium ${MATCH_MEDIUM}–${MATCH_HIGH - 1} · low below ${MATCH_MEDIUM} · not part of the score`} rows={[
            ["Same domain as the company website", "+30", "good"],
            ["Company / website name in the email (part of it +10)", "+22", "good"],
            ["Free mail (gmail…) with the company name (part +10)", "+22", "good"],
            ["Free mail without the name · company has no website", "0", "info"],
            ["Some other domain", "−10", "bad"],
            ["+ first / last name of a person found on that site", "+15", "good"],
            ["+ branch / suburb name in the email", "+3", "good"],
          ]} />
          <Block title="4. Business match: evidence (together at most +20)" rows={[
            ["Listing the company manages (Uberall, Birdeye…)", "+8", "good"],
            ["Found on its website · on the contact / about page", "+5 · +5", "good"],
            ["Facebook page · structured data (JSON-LD)", "+3 · +3", "good"],
            ["(the 5 above together at most +12)", "", "info"],
            ["Same email in 2 of Overture / Google / website (all 3: +15)", "+10", "good"],
          ]} />
        </div>

        <div className="space-y-3">
          <Block title="5. Business match: minus points and limits" rows={[
            ["Same email on 3+ unrelated companies", "−50", "bad"],
            ["In “site by / designed by” text (web designer)", "−40", "bad"],
            ["Many listings on a domain that is not theirs", "−15", "bad"],
            ["Also used by 1 unrelated company", "−10", "bad"],
            ["Domain one letter away from the company website's", `−${NEAR_PENALTY}`, "bad"],
            ["Free mail not found on the company's own website (only in listings)", `max ${FREE_OFF_SITE_MAX}`, "warn"],
          ]} />
          <Block title="6. Do not contact · flags (no points)" rows={[
            ["No-reply address · unsubscribed · marked an email as spam", "do not contact", "bad"],
            ["On the do-not-contact list (email_event.py)", "do not contact", "bad"],
            ["Hard bounce", "invalid + do not contact", "bad"],
            ["Role address (info@, sales@) · free mail · looks random: shown, never rejected", "0", "info"],
          ]} />
        </div>
      </div>

      <p className="mt-3 text-xs text-slate-500">
        <b className="text-slate-700">Steps 6–8 (our own mail server check):</b> the only way to know a mailbox exists
        before sending. It talks to the domain&apos;s mail server like a sender would and stops before any email is sent.
        It runs for the checks you start on this page; an email it did not reach stays{" "}
        <Badge s="unverified">Unverified</Badge>, whatever its <Badge s="high" match>business match</Badge>.
      </p>
    </details>
  );
}
