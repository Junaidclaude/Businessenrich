// People finder > Find email: the evidence behind one person's result — every address that was considered, the score
// it got and why, and what the mail server said about it. Shown expandable under each person in a search (FindEmailTab).
// Nothing new is stored: the flags come from the find's cands (web/lib/peopleEmail.ts Cand, set by lib/peopleEmail.ts
// and engine/people_find.py) and the answers from email_verify_items.
import { patternExample } from "@/lib/emailFinder";
import type { Cand } from "@/lib/peopleEmail";

/** the mail server's answer for one address (email_verify_items), for the addresses that were asked */
export type Smtp = { status: string; smtp_result: string; reasons: string[] };

/** the score pill (0..100), shared with FindEmailTab */
export function Score({ v }: { v: number }) {
  const tone = v >= 70 ? "bg-emerald-100 text-emerald-800" : v >= 35 ? "bg-amber-100 text-amber-800"
    : v > 0 ? "bg-slate-100 text-slate-600" : "bg-rose-50 text-rose-700";
  return <span className={`inline-block min-w-[2.25rem] rounded-md px-1.5 py-0.5 text-center text-xs font-semibold tabular-nums ${tone}`}>{v}</span>;
}

/** how this address was chosen (its flags: web/lib/peopleEmail.ts Cand) */
function role(c: Cand): { text: string; tone: string } {
  if (c.via) return { text: `public profile (${c.via.replace("+", " + ")})`, tone: "bg-violet-50 text-violet-700" };
  if (c.t) return { text: "company format", tone: "bg-indigo-50 text-indigo-700" };
  if (c.v) return { text: "next to the format", tone: "bg-sky-50 text-sky-700" };
  if (c.u) return { text: "other combination", tone: "bg-slate-100 text-slate-600" };
  return { text: "usual combination", tone: "bg-slate-50 text-slate-500" };
}

/** why this address got the score it did */
function scoreWhy(c: Cand): string {
  if (c.via) return "a public profile uses this exact address";
  if (c.t) return "the company's own format — it keeps its chance even when the other guesses are refused";
  if (c.v) return "a fallback, asked only when the company format is refused";
  if (c.u) return "asked only after every format address was refused";
  if (!c.s) return "not a likely combination for this domain";
  return "from how often this pattern is used at this domain and across all companies";
}

/** what the mail server said about this address (or why it was not asked) */
function answer(c: Cand, s?: Smtp): { text: string; tone: string } {
  if (s && (s.status === "verified" || s.smtp_result === "accepted"))
    return { text: "accepted ✓", tone: "bg-emerald-100 text-emerald-800" };
  if (s && (s.smtp_result === "catch_all" || s.reasons.includes("accept_all")))
    return { text: "catch-all — says yes to every address", tone: "bg-amber-100 text-amber-800" };
  if (s && (s.status === "invalid" || s.smtp_result === "rejected" || s.reasons.includes("mailbox_not_found")))
    return { text: "rejected — no such mailbox", tone: "bg-rose-50 text-rose-700" };
  if (s && s.smtp_result)   // blocked / not_probed / unknown: the honest answer (status unknown, never "invalid")
    return { text: s.smtp_result.replace(/_/g, " ") + (s.reasons.length ? ` (${s.reasons.join(", ")})` : ""), tone: "bg-slate-100 text-slate-600" };
  if (c.r) return { text: "refused in an earlier check", tone: "bg-rose-50 text-rose-700" };
  if (c.a) return { text: "asked — no answer yet", tone: "bg-slate-100 text-slate-500" };
  return { text: "not asked", tone: "bg-slate-50 text-slate-400" };
}

/** every address considered for one person, asked first then by score: its score, how it was chosen and why, and the
 *  mail server's answer (the row used as the best email is highlighted) */
export default function Evidence({ cands, items, best }: { cands: Cand[]; items: Map<string, Smtp>; best: string }) {
  const sorted = [...cands].sort((a, b) => Number(!!b.a) - Number(!!a.a) || b.s - a.s);
  const th = "px-2 py-1 text-left text-[10px] font-semibold uppercase tracking-wider text-slate-400";
  const td = "border-t border-slate-200/70 px-2 py-1.5 align-top";
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-slate-50/60">
      <table className="w-full text-xs">
        <thead>
          <tr>
            <th className={th}>Address</th><th className={th}>Score</th><th className={th}>How chosen</th>
            <th className={th}>Why that score</th><th className={th}>Mail server said</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((c) => {
            const r = role(c), a = answer(c, items.get(c.e));
            const isBest = !!best && c.e === best;
            return (
              <tr key={c.e} className={isBest ? "bg-emerald-50" : ""}>
                <td className={`${td} whitespace-nowrap font-mono text-slate-700`}>
                  {c.e}
                  {isBest && <span className="ml-1.5 rounded bg-emerald-600 px-1 py-0.5 text-[9px] font-semibold text-white">best</span>}
                </td>
                <td className={td}><Score v={c.s} /></td>
                <td className={td}>
                  <span className={`rounded px-1.5 py-0.5 font-medium ${r.tone}`}>{r.text}</span>
                  <div className="mt-0.5 font-mono text-[10px] text-slate-400">{patternExample(c.p)}</div>
                </td>
                <td className={`${td} max-w-[18rem] text-slate-500`}>{scoreWhy(c)}</td>
                <td className={td}><span className={`rounded px-1.5 py-0.5 font-semibold ${a.tone}`}>{a.text}</span></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
