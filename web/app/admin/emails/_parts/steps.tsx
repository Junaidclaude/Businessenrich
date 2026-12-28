import Link from "next/link";
import { MATCH_HELP, MATCH_STYLE, MATCH_TEXT, PROVISIONAL, PROVISIONAL_HELP, mailboxTested, reasonText } from "@/lib/emailCheck";
import {
  BIZ_PASS, MATCH_BANDS, PHASES, SCORE_BANDS, STATE_BAR, STATE_ICON, STATE_ORDER, STATE_STYLE, STATE_TEXT, STEPS, matchBreakdown,
  phaseOf, scoreBreakdown, type ScoreBreakdown, type StepDef, type StepKey, type StepState, type StepTally,
} from "@/lib/emailSteps";
import { StatusBadge, n, pct } from "./ui";

// The step view of Admin > Email verifier: which step every email passed or failed, and what the email checker is
// doing now. The rules are in lib/emailSteps.ts (the same as steps() in engine/email_rules.py).

type Info = { domain?: string; mx?: string; suggestion?: string };
const MAILBOX_STEPS: StepKey[] = ["smtp", "mailbox", "catch_all"];

/** one line of plain words for one step of one email */
export function stepNote(def: StepDef, st: StepState, reasons: string[], info: Info = {}): string {
  const pick = (codes: string[]) => codes.find((c) => reasons.includes(c));
  switch (st) {
    case "skip":
      return def.key === "mail_server" && reasons.includes("dns_broken") ? "cannot be checked while the DNS is broken" : "not reached: an earlier step failed";
    case "wait": return "the domain is being looked up…";
    case "off": return MAILBOX_STEPS.includes(def.key) ? "not tested: the mailbox check runs only for checks started on this page" : "not compared: no company given";
    case "unknown":
      if (def.key === "smtp" || def.key === "mailbox")
        return reasonText(pick(["smtp_ip_blocked", "smtp_not_probed", "smtp_no_connect"]) ?? (def.key === "smtp" ? "smtp_no_connect" : "smtp_unknown"));
      if (def.key === "catch_all") return reasonText("catch_all_unclear");
      return reasonText(reasons.includes("unreachable_domain") ? "unreachable_domain" : "dns_failed");
    case "fail": case "warn": {
      if (def.key === "spelling" && info.suggestion) return `typo: did you mean ${info.suggestion}?`;
      const c = pick(st === "fail" ? def.fail : def.warn);
      if (def.key === "business" && c === "free_email") return "free email without the company name in it";
      return c ? reasonText(c) : STATE_TEXT[st];
    }
    case "pass":
      switch (def.key) {
        case "format": return reasons.includes("fixed_format") ? "OK (cleaned: spaces, mailto: or dots removed)" : "OK";
        case "spelling": return "no typo found";
        case "blocklist": return "not a throw-away, template or tool address";
        case "domain": return info.domain ? `${info.domain} exists` : "the domain exists";
        case "mail_server": return info.mx ? `mail server found: ${info.mx}` : "mail server found";
        case "smtp": return "the mail server answered our check";
        case "mailbox": return reasonText("mailbox_ok");
        case "catch_all": return "a made-up address was refused: the yes means something";
        case "looks_real": return "looks like a real name or word";
        case "business": { const c = pick(BIZ_PASS); return c ? reasonText(c) : "fits the company"; }
        case "shared": return reasons.includes("chain") ? reasonText("chain") : reasons.includes("shared_owner") ? reasonText("shared_owner") : "not on unrelated companies";
      }
  }
  return STATE_TEXT[st];
}

export function StateChip({ st, size = "sm", title }: { st: StepState; size?: "xs" | "sm"; title?: string }) {
  const dim = size === "xs" ? "h-4 w-4 text-[9px]" : "h-5 w-5 text-[11px]";
  return (
    <span title={title} className={`inline-flex shrink-0 items-center justify-center rounded font-bold ring-1 ring-inset ${dim} ${STATE_STYLE[st]}`}>
      <span aria-hidden="true">{STATE_ICON[st]}</span><span className="sr-only">{STATE_TEXT[st]}</span>
    </span>
  );
}

/** 11 tiny chips in a table row (hover = the step and why); a gap between the score steps (1–8) and the rest */
export function StepDots({ states, reasons, info }: { states: Record<StepKey, StepState>; reasons: string[]; info?: Info }) {
  return (
    <div className="flex items-center gap-[3px]">
      {STEPS.map((s) => (
        <span key={s.key} className={s.n === 9 ? "ml-1.5" : ""}>
          <StateChip st={states[s.key]} size="xs" title={`${s.n} ${s.label}: ${STATE_TEXT[states[s.key]]}, ${stepNote(s, states[s.key], reasons, info)}`} />
        </span>
      ))}
    </div>
  );
}

/** the column header above StepDots: step numbers in the same places */
export function StepDotsHead() {
  return (
    <div className="flex items-center gap-[3px] font-mono text-[9px] font-semibold normal-case tracking-normal text-slate-400">
      {STEPS.map((s) => <span key={s.key} title={s.label} className={`inline-block w-4 text-center ${s.n === 9 ? "ml-1.5" : ""}`}>{s.n}</span>)}
    </div>
  );
}

/** every step of one email, in words (the result of a single check) */
export function CheckList({ states, reasons, info }: { states: Record<StepKey, StepState>; reasons: string[]; info: Info }) {
  const group = (g: "score" | "extra") => STEPS.filter((s) => s.group === g);
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {(["score", "extra"] as const).map((g) => (
        <div key={g}>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{g === "score" ? "Does the mailbox exist? (score)" : "Other checks (no score points)"}</div>
          <ol className="space-y-1">
            {group(g).map((s) => (
              <li key={s.key} className="flex items-start gap-2 text-sm">
                <StateChip st={states[s.key]} />
                <div className="min-w-0 leading-5">
                  <span className="font-medium text-slate-800">{s.n}. {s.label}</span>{" "}
                  <span className="text-[11px] font-medium tabular-nums text-slate-400">{s.pts}</span>{" "}
                  <span className={states[s.key] === "fail" ? "text-red-700" : states[s.key] === "warn" ? "text-amber-800" : "text-slate-500"}>
                    {stepNote(s, states[s.key], reasons, info)}
                  </span>
                </div>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ the stage bar
type PhaseState = "done" | "now" | "todo" | "off" | "failed" | "stopped";
export type RunLike = {
  status: string; step: string; counts: Record<string, unknown> | null; pairs_total: number; pairs_done: number;
  domains_total: number; domains_done: number; level?: string;
};

/** In line → Read → Rules → Domain lookup → Mailbox → Score → Save, with the one running now */
export function Stepper({ run, compact = false }: { run: RunLike; compact?: boolean }) {
  const ended = run.status === "failed" || run.status === "stopped";
  const cur = ended ? phaseOf(String(run.counts?.last_step ?? ""), "running") : phaseOf(run.step, run.status);
  const smtp = run.level === "smtp";
  const states: PhaseState[] = PHASES.map((p, i) => {
    if (i < cur) return p.key === "mailbox" && !smtp ? "off" : "done";
    if (i === cur) return ended ? (run.status as PhaseState) : p.key === "mailbox" && !smtp ? "off" : "now";
    return p.key === "mailbox" && !smtp ? "off" : "todo";
  });
  const sub = (key: string, st: PhaseState) => {
    if (key === "queue") return st === "now" ? "waiting" : "";
    if (key === "rules") return run.pairs_total ? `${n(run.pairs_total)} emails` : "";
    if (key === "dns") {
      if (st === "now") return run.domains_total ? `${n(run.domains_done)} / ${n(run.domains_total)} domains` : "starting";
      if (st === "done") return run.domains_total ? `${n(run.domains_total)} domains` : "recent answers kept";
      return "";
    }
    if (key === "mailbox") return st === "off" ? "off · port 25" : "";
    if (key === "score") {
      if (st === "now") return run.pairs_total ? `${n(run.pairs_done)} / ${n(run.pairs_total)}` : "";
      if (st === "done") return run.pairs_total ? `${n(run.pairs_total)} scored` : "";
    }
    if (key === "save") return st === "done" ? "saved" : "";
    return "";
  };
  const circle: Record<PhaseState, string> = {
    done: "bg-emerald-500 text-white ring-emerald-500", now: "bg-white text-blue-600 ring-blue-500", todo: "bg-white text-slate-400 ring-slate-200",
    off: "bg-slate-50 text-slate-400 ring-slate-200", failed: "bg-red-500 text-white ring-red-500", stopped: "bg-slate-500 text-white ring-slate-500",
  };
  return (
    <ol className={`grid grid-cols-7 ${compact ? "gap-0.5" : "gap-1"}`} aria-label="Stages of this check">
      {PHASES.map((p, i) => {
        const st = states[i];
        const lineDone = i < cur;
        return (
          <li key={p.key} className="relative flex min-w-0 flex-col items-center text-center" title={`${p.label}: ${p.what}`}>
            {i > 0 && <span className={`absolute right-1/2 top-3 -z-0 h-0.5 w-full -translate-y-1/2 ${lineDone || st === "now" || st === "done" ? "bg-emerald-300" : "bg-slate-200"}`} aria-hidden="true" />}
            <span className={`relative z-10 flex h-6 w-6 items-center justify-center rounded-full text-[11px] font-bold ring-2 ring-inset ${circle[st]}`}>
              {st === "done" ? "✓" : st === "now" ? <span className="h-3 w-3 animate-spin rounded-full border-2 border-blue-500 border-t-transparent" aria-hidden="true" />
                : st === "failed" ? "✕" : st === "stopped" ? "■" : st === "off" ? "○" : i + 1}
            </span>
            <span className={`mt-1 w-full truncate text-[11px] font-semibold ${st === "now" ? "text-blue-700" : st === "failed" ? "text-red-700" : st === "todo" || st === "off" ? "text-slate-400" : "text-slate-700"}`}>{p.label}</span>
            {!compact && <span className="w-full truncate text-[10px] tabular-nums text-slate-500">{st === "failed" ? "failed here" : st === "stopped" ? "stopped here" : sub(p.key, st)}</span>}
            {!compact && p.key === "dns" && st === "now" && run.domains_total > 0 && (
              <span className="mt-0.5 h-1 w-4/5 overflow-hidden rounded-full bg-slate-100"><span className="block h-full rounded-full bg-blue-500" style={{ width: `${(run.domains_done * 100) / run.domains_total}%` }} /></span>
            )}
            {!compact && p.key === "score" && st === "now" && run.pairs_total > 0 && (
              <span className="mt-0.5 h-1 w-4/5 overflow-hidden rounded-full bg-slate-100"><span className="block h-full rounded-full bg-blue-500" style={{ width: `${(run.pairs_done * 100) / run.pairs_total}%` }} /></span>
            )}
          </li>
        );
      })}
    </ol>
  );
}

// ------------------------------------------------------------------------------------------------ step results
const COUNT_STATES: StepState[] = ["pass", "warn", "fail"];
const MUTED_STATES: StepState[] = ["unknown", "wait", "skip", "off"];

/** each step: how many emails passed / got a warning / failed; a click on a number lists those emails */
export function StepFunnel({ tally, href, sel }: {
  tally: StepTally | null; href?: (step: StepKey, st: StepState) => string; sel?: string;
}) {
  const total = tally ? Object.values(tally.format ?? {}).reduce((a, b) => a + (b ?? 0), 0) : 0;
  const rows = (g: "score" | "extra") => STEPS.filter((s) => s.group === g);
  return (
    <div className="space-y-4">
      {(["score", "extra"] as const).map((g) => (
        <div key={g}>
          <div className="mb-1.5 flex items-baseline justify-between gap-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{g === "score" ? "Does the mailbox exist? (steps 1–8, the score)" : "Other checks (steps 9–11)"}</h3>
            <span className="text-[11px] text-slate-400">{g === "score" ? "each test adds the points it proves; a fail in 1–5 or 7 makes the email invalid" : "looks real is a flag; 10–11 make the business match: neither changes the score"}</span>
          </div>
          <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
            {rows(g).map((s) => {
              const t = tally?.[s.key] ?? {};
              const can = (st: StepState) => (st === "fail" && s.fail.length > 0) || (st === "warn" && s.warn.length > 0) || st === "pass";
              return (
                <li key={s.key} className="grid items-center gap-x-4 gap-y-1.5 px-3 py-2 md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_auto]">
                  <div className="flex min-w-0 items-start gap-2.5">
                    <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-bold text-slate-600">{s.n}</span>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-slate-800">{s.label} <span className="text-[11px] font-medium tabular-nums text-slate-400">{s.pts}</span></div>
                      <div className="truncate text-xs text-slate-500" title={s.what}>{s.what}</div>
                    </div>
                  </div>
                  {tally ? (
                    <div className="flex h-2 w-full gap-[2px] overflow-hidden rounded-full bg-slate-100" role="img"
                         aria-label={STATE_ORDER.filter((st) => t[st]).map((st) => `${STATE_TEXT[st]} ${pct(t[st] ?? 0, total)}`).join(", ")}>
                      {total > 0 && STATE_ORDER.filter((st) => (t[st] ?? 0) > 0).map((st) => (
                        <div key={st} className={STATE_BAR[st]} style={{ width: `${((t[st] ?? 0) * 100) / total}%` }} title={`${STATE_TEXT[st]}: ${n(t[st])}`} />
                      ))}
                    </div>
                  ) : <div className="hidden md:block" />}
                  <div className="flex flex-wrap items-center justify-end gap-1 text-xs tabular-nums">
                    {tally && COUNT_STATES.filter((st) => can(st)).map((st) => {
                      const v = t[st] ?? 0;
                      const key = `${s.key}.${st}`;
                      const body = <><span aria-hidden="true">{STATE_ICON[st]}</span> {n(v)}<span className="sr-only"> {STATE_TEXT[st]}</span></>;
                      const cls = `inline-flex min-w-[3.5rem] items-center justify-center gap-0.5 rounded-md px-1.5 py-0.5 font-semibold ring-1 ring-inset ${v ? STATE_STYLE[st] : "bg-white text-slate-300 ring-slate-100"}`;
                      return v && href && st !== "pass"
                        ? <Link key={st} href={href(s.key, st)} title={`show the ${n(v)} emails: ${STATE_TEXT[st]}`} className={`${cls} hover:brightness-95 ${sel === key ? "outline outline-2 outline-offset-1 outline-indigo-400" : ""}`}>{body}</Link>
                        : <span key={st} className={cls} title={STATE_TEXT[st]}>{body}</span>;
                    })}
                    {tally && MUTED_STATES.filter((st) => (t[st] ?? 0) > 0).map((st) => (
                      st === "unknown" && href
                        ? <Link key={st} href={href(s.key, st)} className={`rounded-md px-1.5 py-0.5 text-slate-600 ring-1 ring-inset ring-slate-200 hover:bg-slate-50 ${sel === `${s.key}.${st}` ? "outline outline-2 outline-offset-1 outline-indigo-400" : ""}`}>? {n(t[st])} {STATE_TEXT.unknown}</Link>
                        : <span key={st} className="px-1 text-slate-400" title={STATE_TEXT[st]}>{STATE_ICON[st]} {n(t[st])} {STATE_TEXT[st]}</span>
                    ))}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** the legend under a table of StepDots */
export function StateLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
      {(["pass", "warn", "fail", "unknown", "wait", "skip", "off"] as StepState[]).map((st) => (
        <span key={st} className="inline-flex items-center gap-1"><StateChip st={st} size="xs" />{STATE_TEXT[st]}</span>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ the score
const fmt = (p: number) => (p > 0 ? `+${p}` : p < 0 ? `−${-p}` : "0");
const linesText = (b: ScoreBreakdown) =>
  b.lines.map((l) => `${l.label}${l.pts !== null ? ` ${fmt(l.pts)}` : l.note ? ` (${l.note})` : ""}`).join("\n") + `\n= ${b.total}`;

/** "1. Format +5 · … = 30": for a hover on a score (saved = the score in the database). status unknown: the score
 *  is provisional (an answer is still missing) */
export function scoreTitle(reasons: string[] | null | undefined, saved?: number, status = ""): string {
  return linesText(scoreBreakdown(reasons, saved)) + (status === "unknown" ? `\n${PROVISIONAL_HELP}` : "");
}

/** a score with its breakdown on hover; an unknown email's score is marked provisional */
export function ScoreCell({ score, reasons, pending = false, status = "" }: {
  score: number; reasons: string[] | null | undefined; pending?: boolean; status?: string;
}) {
  if (pending) return null;
  return (
    <span className="whitespace-nowrap">
      <span className="cursor-help border-b border-dotted border-slate-300 tabular-nums" title={scoreTitle(reasons, score, status)}>{score}</span>
      {status === "unknown" && <span className="ml-1 text-[10px] font-medium uppercase tracking-wide text-slate-400" title={PROVISIONAL_HELP}>{PROVISIONAL}</span>}
    </span>
  );
}

/** the business match of a company's email (high / medium / low + its number), its lines on hover; "—" when it was
 *  not compared (an email on its own, or an invalid / do-not-contact one) */
export function MatchCell({ match, score, reasons, rel = "" }: {
  match: string | null | undefined; score: number | null | undefined; reasons?: string[] | null; rel?: string;
}) {
  if (!match) return <span className="text-xs text-slate-300" title="not compared with a company">—</span>;
  const title = `${MATCH_TEXT[match] ?? match}: ${MATCH_HELP[match] ?? ""}` + (reasons ? `\n\n${linesText(matchBreakdown(reasons, rel, score))}` : "");
  return (
    <span className={`inline-flex cursor-help items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${MATCH_STYLE[match] ?? MATCH_STYLE.medium}`} title={title}>
      {MATCH_TEXT[match] ?? match}{score !== null && score !== undefined ? <span className="tabular-nums opacity-70">{score}</span> : null}
    </span>
  );
}

function LinesTable({ b, caption, total }: { b: ScoreBreakdown; caption: string; total: React.ReactNode }) {
  return (
    <table className="w-full text-sm">
      <caption className="mb-1 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500">{caption}</caption>
      <tbody>
        {b.lines.map((l, i) => (
          <tr key={i} className="border-b border-slate-100 last:border-0">
            <td className="py-1 pr-3 text-slate-700">{l.label}</td>
            <td className={`whitespace-nowrap py-1 text-right font-semibold tabular-nums ${l.pts === null ? "text-slate-500" : l.pts > 0 ? "text-emerald-700" : l.pts < 0 ? "text-red-700" : "text-slate-500"}`}>
              {l.pts !== null ? fmt(l.pts) : l.note ?? ""}
            </td>
          </tr>
        ))}
        {total}
      </tbody>
    </table>
  );
}

/** how the score of one email was made, line by line */
export function ScoreTable({ reasons, status, score }: { reasons: string[]; status: string; score?: number }) {
  const b = scoreBreakdown(reasons, score);
  return (
    <LinesTable b={b} caption="How the score was made (does the mailbox exist?)" total={<>
      <tr className="border-t-2 border-slate-200">
        <td className="pt-1.5 pr-3 font-semibold text-slate-900">Score <span className="font-normal text-slate-500">({SCORE_BANDS})</span></td>
        <td className="whitespace-nowrap pt-1.5 text-right"><span className="mr-2 text-base font-bold tabular-nums text-slate-900">{b.total}</span><StatusBadge s={status} tested={mailboxTested(reasons)} /></td>
      </tr>
      {status === "unknown" && <tr><td colSpan={2} className="pt-1 text-xs text-slate-500">{PROVISIONAL_HELP}</td></tr>}
    </>} />
  );
}

/** how the business match of a company's email was made, line by line */
export function MatchTable({ reasons, match, score, rel = "" }: { reasons: string[]; match: string; score?: number; rel?: string }) {
  const b = matchBreakdown(reasons, rel, score);
  return (
    <LinesTable b={b} caption="Business match (does it fit the company? not part of the score)" total={
      <tr className="border-t-2 border-slate-200">
        <td className="pt-1.5 pr-3 font-semibold text-slate-900">Match <span className="font-normal text-slate-500">({MATCH_BANDS})</span></td>
        <td className="whitespace-nowrap pt-1.5 text-right"><MatchCell match={match} score={b.total} /></td>
      </tr>
    } />
  );
}
