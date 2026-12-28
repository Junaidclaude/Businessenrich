import Link from "next/link";
import {
  CHECKER_ONLINE_SECONDS, JOB_STYLE, JOB_TEXT, MAILBOX_UNTESTED, MAILBOX_UNTESTED_HELP, OLD_STATUSES, REASON_TONE, STATUS_ICON, STATUS_STYLE, STATUS_TEXT,
  TONE_STYLE, reasonText,
} from "@/lib/emailCheck";

// Small shared pieces of Admin > Email check (server-rendered, no state).

export const n = (x: number | null | undefined) => (x ?? 0).toLocaleString();
export const pct = (a: number, b: number) => (b ? `${Math.round((a * 1000) / b) / 10}%` : "–");
export const when = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleString("en-AU", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
export const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v ?? "").trim();

export const card = "rounded-xl border border-slate-200 bg-white shadow-sm";
export const label = "text-[11px] font-semibold uppercase tracking-wider text-slate-500";
export const input = "w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm placeholder:text-slate-400 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100";
export const btn = "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold shadow-sm transition disabled:cursor-not-allowed disabled:opacity-40";
export const btnPrimary = `${btn} bg-indigo-600 text-white hover:bg-indigo-700`;
export const btnGhost = `${btn} border border-slate-200 bg-white text-slate-700 hover:bg-slate-50`;
export const th = "whitespace-nowrap border-b border-slate-200 bg-slate-50 px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wider text-slate-500";
export const td = "border-b border-slate-100 px-3 py-2 align-middle";

/** status pill: icon + word (colour never alone). An OLD "likely good" result (rules v5, before the mailbox could be
 *  tested) also says "mailbox untested" unless a mail server confirmed it; note = false leaves that out (headings). */
export function StatusBadge({ s, big = false, tested = false, note = true }: { s: string; big?: boolean; tested?: boolean; note?: boolean }) {
  const pill = (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full font-semibold ring-1 ring-inset ${big ? "px-2.5 py-1 text-sm" : "px-2 py-0.5 text-xs"} ${STATUS_STYLE[s] ?? STATUS_STYLE.unknown}`}>
      <span aria-hidden="true">{STATUS_ICON[s] ?? "?"}</span>{STATUS_TEXT[s] ?? s}
    </span>
  );
  if (!note || tested || !OLD_STATUSES.includes(s)) return pill;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
      {pill}<span className={`whitespace-nowrap text-slate-500 ${big ? "text-xs" : "text-[11px]"}`} title={MAILBOX_UNTESTED_HELP}>{MAILBOX_UNTESTED}</span>
    </span>
  );
}

export function JobPill({ s }: { s: string }) {
  return <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${JOB_STYLE[s] ?? JOB_STYLE.stopped}`}>
    {s === "running" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-blue-500" aria-hidden="true" />}{JOB_TEXT[s] ?? s}
  </span>;
}

export function ReasonChip({ code }: { code: string }) {
  if (!code) return null;
  return <span className={`inline-block max-w-full truncate rounded px-1.5 py-0.5 text-xs ${TONE_STYLE[REASON_TONE[code] ?? "info"]}`} title={reasonText(code)}>{reasonText(code)}</span>;
}

/** thin progress bar */
export function Bar({ value, total, cls = "bg-indigo-500" }: { value: number; total: number; cls?: string }) {
  const w = total ? Math.min(100, (value * 100) / total) : 0;
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100" role="img" aria-label={pct(value, total)}>
      <div className={`h-full rounded-full ${cls}`} style={{ width: `${w}%` }} />
    </div>
  );
}

export const STATUS_BAR: Record<string, string> = {
  verified: "bg-emerald-500", unverified: "bg-sky-500", risky: "bg-amber-400", invalid: "bg-red-500", unknown: "bg-slate-400",
  suppressed: "bg-slate-800", unchecked: "bg-slate-200", pending: "bg-blue-300",
  old: "bg-sky-300", likely_good: "bg-sky-300", deliverable_unverified: "bg-sky-300", valid: "bg-sky-300",   // older rules
};

/** one stacked bar (verified / unverified / risky / ...), 2px white gaps between parts; the tiles next to it name the parts */
export function StackBar({ parts, total }: { parts: { key: string; value: number }[]; total: number }) {
  const shown = parts.filter((p) => p.value > 0);
  return (
    <div className="flex h-2 w-full gap-[2px] overflow-hidden rounded-full bg-slate-100" role="img"
         aria-label={shown.map((p) => `${p.key === "old" ? "older rules" : STATUS_TEXT[p.key] ?? p.key} ${pct(p.value, total)}`).join(", ")}>
      {total > 0 && shown.map((p) => <div key={p.key} className={STATUS_BAR[p.key] ?? "bg-slate-300"} style={{ width: `${(p.value * 100) / total}%` }} />)}
    </div>
  );
}

/** compact number tile; clickable when href is given */
export function Kpi({ title, value, sub, href, active = false, status }: {
  title: string; value: number; sub?: string; href?: string; active?: boolean; status?: string;
}) {
  const body = (
    <>
      <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
        {status && <span className={`inline-flex h-4 w-4 items-center justify-center rounded-full text-[10px] font-bold ring-1 ring-inset ${STATUS_STYLE[status] ?? STATUS_STYLE.unknown}`} aria-hidden="true">{STATUS_ICON[status] ?? "–"}</span>}
        {title}
      </div>
      <div className="mt-0.5 text-xl font-bold tabular-nums tracking-tight text-slate-900">{n(value)}</div>
      {sub && <div className="text-xs text-slate-500">{sub}</div>}
    </>
  );
  const cls = `block rounded-lg border px-3 py-2 transition ${active ? "border-indigo-300 bg-indigo-50/60 ring-1 ring-indigo-200" : "border-slate-200 bg-white"}`;
  return href ? <Link href={href} className={`${cls} hover:border-indigo-200 hover:bg-indigo-50/40`}>{body}</Link> : <div className={cls}>{body}</div>;
}

export type Beat = { name: string; last_seen: string; state: string; message: string;
  ip_status?: string; ip_note?: string; ip_checked_at?: string | null; smtp_mode?: string };
/** one mail server in the mailbox check's circuit breaker (email_smtp_hosts): about OUR IP, never about a mailbox */
export type SmtpHost = { checker: string; host: string; provider: string; state: string; reason: string; last_code: number;
  last_text: string; paused_until: string | null; updated_at: string };

/** ONE line, only when the mailbox test cannot work from the checker's machine (about OUR IP, never a mailbox) */
export function IpStatus({ beats, hosts }: { beats: Beat[]; hosts: SmtpHost[] }) {
  const b = checkerOnline(beats); // an offline checker's old IP status says nothing about now (the badge says offline)
  if (!b) return null;
  const open = hosts.filter((h) => h.checker === b.name && h.paused_until && new Date(h.paused_until).getTime() > Date.now());
  const blockedBy = open.find((h) => h.reason === "ip_blocked")?.host ?? (b.ip_status === "blocked" ? (b.ip_note ?? "").split(":")[0] : "");
  const silent = open.some((h) => h.reason === "no_connect");
  if (!blockedBy && !silent) return null;
  const words = [b.ip_note, ...open.map((h) => `${h.host}: ${h.last_code ? `${h.last_code} ` : ""}${h.last_text}`)].filter(Boolean).join("\n");
  const why = [blockedBy && `${blockedBy} blocks our IP`, silent && "port 25 gets no answer"].filter(Boolean).join(", ");
  return (
    <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900" title={words}>
      Mailbox test not possible right now ({why}). Those emails show “unknown”, not invalid.
    </p>
  );
}

export function checkerOnline(beats: Beat[]) {
  const now = Date.now();
  return beats.find((b) => b.state !== "stopped" && now - new Date(b.last_seen).getTime() < CHECKER_ONLINE_SECONDS * 1000) ?? null;
}

/** "email checker online / offline" (the program on the PC that does the checking) */
export function CheckerBadge({ beats }: { beats: Beat[] }) {
  const on = checkerOnline(beats);
  if (on) {
    return <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200" title={on.message}>
      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />Email checker online{on.state === "working" ? " · working" : ""}
    </span>;
  }
  const last = beats[0];
  const ago = last ? Math.round((Date.now() - new Date(last.last_seen).getTime()) / 60000) : null;
  return <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-200"
               title="Checks wait until it runs on your PC: python engine/worker.py (or python engine/email_validate.py --serve)">
    <span className="h-1.5 w-1.5 rounded-full bg-slate-400" aria-hidden="true" />Email checker offline{ago !== null ? ` · last seen ${ago < 60 ? `${ago} min` : `${Math.round(ago / 60)} h`} ago` : ""}
  </span>;
}

export function OfflineNote() {
  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      The email checker on your PC is not running, so checks wait in line. Start it with <code className="rounded bg-amber-100 px-1">python engine/worker.py</code>
      {" "}(or only the checker: <code className="rounded bg-amber-100 px-1">python engine/email_validate.py --serve</code>).
    </div>
  );
}

/** page numbers: ‹ 1 … 4 5 [6] 7 8 … 40 › */
export function Pager({ page, pages, href }: { page: number; pages: number; href: (p: number) => string }) {
  if (pages <= 1) return null;
  const list: (number | "…")[] = [];
  for (let p = 1; p <= pages; p++) {
    if (p === 1 || p === pages || Math.abs(p - page) <= 1) list.push(p);
    else if (list[list.length - 1] !== "…") list.push("…");
  }
  const a = "min-w-7 rounded-md px-2 py-1 text-center text-sm tabular-nums";
  return (
    <nav className="flex items-center gap-0.5">
      <Link href={href(Math.max(1, page - 1))} aria-disabled={page <= 1} className={`${a} ${page <= 1 ? "pointer-events-none text-slate-300" : "text-slate-600 hover:bg-slate-100"}`}>‹</Link>
      {list.map((p, i) => p === "…" ? <span key={`e${i}`} className="px-1 text-slate-400">…</span>
        : <Link key={p} href={href(p)} className={`${a} ${p === page ? "bg-indigo-600 font-semibold text-white" : "text-slate-600 hover:bg-slate-100"}`}>{p}</Link>)}
      <Link href={href(Math.min(pages, page + 1))} aria-disabled={page >= pages} className={`${a} ${page >= pages ? "pointer-events-none text-slate-300" : "text-slate-600 hover:bg-slate-100"}`}>›</Link>
    </nav>
  );
}
