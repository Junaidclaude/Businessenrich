import Link from "next/link";
import type { SupabaseClient } from "@supabase/supabase-js";
import AutoRefresh from "@/components/admin/AutoRefresh";
import SubmitButton from "@/components/admin/SubmitButton";
import { ITEM_SELECT, JOB_SELECT, mainReason, type VerifyItem, type VerifyJob } from "@/lib/emailCheck";
import { FIND_PREFIX, guessScores, patternExample, patternOf, type Known } from "@/lib/emailFinder";
import { globalWeights, savedFormats, type ProfileCheck, type ProfileChecks } from "@/lib/emailFinderData";
import { findEmail, markFind } from "../actions";
import FindCombos from "./FindCombos";
import { Bar, JobPill, OfflineNote, ReasonChip, StatusBadge, btnPrimary, card, input, label, n, one, td, th, when } from "./ui";

// Admin > Email check > Find email: a person's address at a company. The usual patterns (first.last@, first@,
// flast@ …) are checked as one list by the email checker (no email is sent). The answer:
//   found       the mail server accepted one of them and refused a made-up address
//   accept-all  the server says yes to every address: none can be confirmed, the most common patterns first
//   not found   the server said every pattern does not exist
//   no answer   the server could not be asked / gave no clear answer (asked again later), or the domain takes no mail
// The order of the addresses is learned (lib/emailFinder.ts): the domain's own pattern first (its website, our data,
// earlier finds, your marks), then the patterns used most in our data. Each address can be marked Worked / Bounced,
// by hand or by engine/email_mailbox.py (bounces and replies read from the outreach mailbox).
// Score = the chance the address is the person's: 100 worked (a reply), 99 verified by the mail server, 0 bounced or
// refused; a guess on an accept-all server gets guessScores (the domain's pattern, then our data).

type SP = Record<string, string | string[] | undefined>;
const active = (j: VerifyJob | null | undefined) => !!j && (j.status === "queued" || j.status === "running");
const local = (e: string) => e.split("@")[0];
/** only an address the mail server could not settle gets Worked / Bounced (not a verified or a refused one) */
const unsure = (i: VerifyItem) => !!i.checked_at && i.status !== "verified" && i.status !== "invalid";

/** email_finder_searches (engine/sql/email_check_11.sql); null for searches made before it */
type Search = {
  first_name: string; last_name: string; guess: string; guess_why: string; known: Known[] | null;
  profiles?: ProfileChecks | null;                  // null / missing = searched before this was saved (email_check_13.sql)
};
type Mark = { outcome: "worked" | "bounced"; auto: boolean };
type Marks = Map<string, Mark>;

/** public profiles found for this search's guesses: address -> "gravatar" | "pgp" | "gravatar+pgp" */
function profilesOf(search: Search | null): Map<string, string> {
  return new Map((search?.known ?? []).filter((k) => k.src === "public" && k.via).map((k) => [k.e, k.via as string]));
}

const PROFILE: Record<string, string> = { gravatar: "Gravatar profile", pgp: "PGP key" };
const profileText = (via: string) => via.split("+").map((v) => PROFILE[v] ?? v).join(" + ");

/** the score of each address (null = not answered yet); a public profile = 90 (the address exists, the mail server
 *  could not say) */
function scoresOf(items: VerifyItem[], marks: Marks, search: Search | null, global: Record<string, number> | null,
                  first: string, last: string): Map<number, number | null> {
  const pub = profilesOf(search);
  const out = new Map<number, number | null>();
  const worked = items.some((i) => marks.get(i.email)?.outcome === "worked" || i.status === "verified");
  const guesses = items.filter((i) => unsure(i) && !marks.has(i.email));
  const known: Known[] = [
    ...(search?.known ?? []),
    ...items.flatMap((i): Known[] => {
      const m = marks.get(i.email);
      return m ? [{ e: i.email, src: "feedback", p: patternOf(local(i.email), first, last), bad: m.outcome === "bounced" }] : [];
    }),
  ];
  const g = worked || !global ? [] : guessScores(guesses.map((i) => patternOf(local(i.email), first, last)), known, global);
  const gi = new Map(guesses.map((i, k) => [i.id, g[k] ?? 0]));
  for (const i of items) {
    const m = marks.get(i.email);
    out.set(i.id, m ? (m.outcome === "worked" ? 100 : 0)
      : i.status === "verified" ? 99 : i.status === "invalid" ? 0
      : !i.checked_at ? null : worked ? 0 : pub.has(i.email) ? 90 : (gi.get(i.id) ?? 0));
  }
  return out;
}

function Score({ v }: { v: number | null | undefined }) {
  if (v == null) return <span className="text-xs text-slate-300">–</span>;
  const tone = v >= 70 ? "bg-emerald-100 text-emerald-800" : v >= 35 ? "bg-amber-100 text-amber-800" : v > 0 ? "bg-slate-100 text-slate-600" : "bg-rose-50 text-rose-700";
  return <span className={`inline-block min-w-[2.5rem] rounded-md px-1.5 py-0.5 text-center text-xs font-semibold tabular-nums ${tone}`}>{v}</span>;
}

/** the person's name: from the search, else from the label ("Find: Jane Smith @ shop.com.au") */
function personOf(job: VerifyJob, search: Search | null): [string, string] {
  if (search) return [search.first_name, search.last_name];
  const words = job.label.slice(FIND_PREFIX.length).split(" @ ")[0].split(" ");
  return [words[0] ?? "", words.slice(1).join(" ")];
}

/** why the addresses are in this order (one line, shown with an accept-all answer) */
function OrderNote({ search }: { search: Search | null }) {
  if (search?.guess) {
    return <p className="mt-1">This domain writes addresses as <span className="font-mono">{patternExample(search.guess)}</span> ({search.guess_why}), so that pattern is first.</p>;
  }
  return <p className="mt-1">Nothing known about this domain&apos;s addresses{search?.guess_why ? ` (${search.guess_why})` : ""}: the order is how often each pattern is used in our data.</p>;
}

function Verdict({ job, items, search, marks, scores }: {
  job: VerifyJob; items: VerifyItem[]; search: Search | null; marks: Marks; scores: Map<number, number | null>;
}) {
  const box = "rounded-lg border px-4 py-3 text-sm";
  if (active(job)) {
    return (
      <div className={`${box} border-blue-200 bg-blue-50 text-blue-900`}>
        <div className="flex items-center justify-between gap-3">
          <span>Asking the mail server about {n(job.pairs_total)} addresses…</span><AutoRefresh seconds={3} />
        </div>
        <div className="mt-2"><Bar value={job.pairs_done} total={job.pairs_total} /></div>
      </div>
    );
  }
  const found = items.filter((i) => i.status === "verified");
  const worked = items.filter((i) => marks.get(i.email)?.outcome === "worked");
  if (worked.length) {
    return (
      <div className={`${box} border-emerald-200 bg-emerald-50 text-emerald-900`}>
        <div className="font-semibold">Found: it worked</div>
        <ul className="mt-1 space-y-0.5">{worked.map((i) => <li key={i.id} className="font-mono text-base">{i.email}</li>)}</ul>
        <p className="mt-1 text-xs text-emerald-800">
          {worked.some((i) => marks.get(i.email)?.auto) ? "A reply came from this address (read from your mailbox)." : "You marked this address as worked."}
        </p>
      </div>
    );
  }
  const acceptAll = items.some((i) => i.smtp_result === "catch_all" || (i.reasons ?? []).includes("accept_all"));
  const pub = profilesOf(search);
  const withProfile = found.length ? [] : items.filter((i) => pub.has(i.email) && marks.get(i.email)?.outcome !== "bounced");
  if (withProfile.length) {
    return (
      <div className={`${box} border-emerald-200 bg-emerald-50 text-emerald-900`}>
        <div className="font-semibold">Found: a public profile uses this address</div>
        <ul className="mt-1 space-y-0.5">
          {withProfile.map((i) => <li key={i.id}><span className="font-mono text-base">{i.email}</span> <span className="text-xs">({profileText(pub.get(i.email) ?? "")})</span></li>)}
        </ul>
        <p className="mt-1 text-xs text-emerald-800">
          Someone set up a {profileText(pub.get(withProfile[0].email) ?? "")} with this exact address, so it exists. No email was sent to find it.
          {acceptAll ? " The mail server says yes to every address, so it could not confirm it itself." : ""}
        </p>
      </div>
    );
  }
  const rejected = items.filter((i) => (i.reasons ?? []).includes("mailbox_not_found"));
  if (found.length) {
    return (
      <div className={`${box} border-emerald-200 bg-emerald-50 text-emerald-900`}>
        <div className="font-semibold">Found{found.length > 1 ? `: the server accepted ${found.length} of them (aliases of one mailbox?)` : ""}</div>
        <ul className="mt-1 space-y-0.5">{found.map((i) => <li key={i.id} className="font-mono text-base">{i.email}</li>)}</ul>
        <p className="mt-1 text-xs text-emerald-800">The mail server accepted this mailbox and refused a made-up address on the same domain.</p>
      </div>
    );
  }
  if (acceptAll) {
    const top = items.filter((i) => marks.get(i.email)?.outcome !== "bounced")
      .sort((a, b) => (scores.get(b.id) ?? 0) - (scores.get(a.id) ?? 0) || a.pos - b.pos).slice(0, 3);
    return (
      <div className={`${box} border-amber-200 bg-amber-50 text-amber-900`}>
        <div className="font-semibold">Accept-all domain: cannot be confirmed by the mail server</div>
        <p className="mt-0.5">The mail server says yes to every address, even a made-up one. Best guesses (score = chance it is theirs):</p>
        <ol className="mt-1 list-decimal space-y-1 pl-5">
          {top.map((i) => <li key={i.id}><span className="font-mono">{i.email}</span> <Score v={scores.get(i.id)} /></li>)}
        </ol>
        <OrderNote search={search} />
        <p className="mt-1 text-xs text-amber-800">Send to the first one. A bounce or a reply in your outreach mailbox marks it by itself (or mark it below).</p>
      </div>
    );
  }
  if (items.length && rejected.length === items.length) {
    return (
      <div className={`${box} border-slate-200 bg-slate-50 text-slate-800`}>
        <div className="font-semibold">Not found</div>
        <p className="mt-0.5">The mail server said none of these {n(items.length)} usual patterns exists. The person may use another format (a nickname, a middle name), or not work there.</p>
      </div>
    );
  }
  const why = items.map((i) => mainReason(i.reasons, i.status, false)).find(Boolean) ?? "";
  return (
    <div className={`${box} border-slate-200 bg-slate-50 text-slate-800`}>
      <div className="font-semibold">No clear answer</div>
      <div className="mt-1"><ReasonChip code={why} /></div>
      <p className="mt-1 text-xs text-slate-500">Nothing here is marked invalid because of that. Search again later.</p>
    </div>
  );
}

/** what Gravatar and keys.openpgp.org said about the guessed addresses: found / none / no answer */
function ProfileLine({ search }: { search: Search | null }) {
  const c = search?.profiles;
  const chip = (name: string, r: ProfileCheck) => {
    const ok = r.asked - r.failed;
    const [cls, text] = r.found.length
      ? ["border-emerald-200 bg-emerald-50 text-emerald-800", `found for ${r.found.join(", ")}`]
      : !ok ? ["border-amber-200 bg-amber-50 text-amber-800", "did not answer"]
      : ["border-slate-200 bg-slate-50 text-slate-600", `none of the ${ok} addresses`];
    return (
      <span className={`rounded-md border px-2 py-0.5 ${cls}`}>
        <b className="font-medium">{name}:</b> {text}{r.failed && ok ? ` (${r.failed} did not answer)` : ""}
      </span>
    );
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
      <span>Public profiles (no email sent):</span>
      {c ? <>{chip("Gravatar", c.gravatar)}{chip("PGP key (keys.openpgp.org)", c.pgp)}</> : <span>not saved for this search</span>}
    </div>
  );
}

/** Worked / Bounced for one address (the latest mark counts; the marked one is shown filled) */
function MarkButtons({ job, email, pattern, m }: { job: number; email: string; pattern: string; m?: Mark }) {
  const b = "rounded-md border px-2 py-0.5 text-xs font-medium";
  const mark = m?.outcome;
  return (
    <form action={markFind} className="flex items-center gap-1 whitespace-nowrap">
      <input type="hidden" name="job" value={job} />
      <input type="hidden" name="email" value={email} />
      <input type="hidden" name="pattern" value={pattern} />
      <SubmitButton name="outcome" value="worked" pendingText="…"
                    className={`${b} ${mark === "worked" ? "border-emerald-600 bg-emerald-600 text-white" : "border-emerald-200 text-emerald-700 hover:bg-emerald-50"}`}>
        Worked
      </SubmitButton>
      <SubmitButton name="outcome" value="bounced" pendingText="…"
                    className={`${b} ${mark === "bounced" ? "border-rose-600 bg-rose-600 text-white" : "border-rose-200 text-rose-700 hover:bg-rose-50"}`}>
        Bounced
      </SubmitButton>
      {m && (
        <SubmitButton name="outcome" value="cleared" pendingText="…" title="remove this mark (a bounce from it stops counting)"
                      className="px-1 text-[11px] text-slate-400 underline hover:text-slate-700">
          Undo
        </SubmitButton>
      )}
      {m?.auto && <span className="text-[11px] text-slate-400">from mailbox</span>}
    </form>
  );
}

export default async function FindTab({ supabase, sp, online }: { supabase: SupabaseClient; sp: SP; online: boolean }) {
  const jobId = Number(one(sp.job)) || 0;
  const [{ data: recent }, jobRes, itemRes, saved] = await Promise.all([
    supabase.from("email_verify_jobs").select(JOB_SELECT).like("label", `${FIND_PREFIX}%`).order("id", { ascending: false }).limit(15),
    jobId ? supabase.from("email_verify_jobs").select(JOB_SELECT).eq("id", jobId).maybeSingle() : Promise.resolve({ data: null }),
    jobId ? supabase.from("email_verify_items").select(ITEM_SELECT).eq("job_id", jobId).order("pos") : Promise.resolve({ data: [] }),
    savedFormats(supabase),
  ]);
  const job = (jobRes.data ?? null) as unknown as VerifyJob | null;
  const items = (itemRes.data ?? []) as unknown as VerifyItem[];
  const finds = (recent ?? []) as unknown as VerifyJob[];
  // the search and its marks (email_check_11.sql; empty before it is run)
  const [searchRes, markRes] = job ? await Promise.all([
    supabase.from("email_finder_searches").select("*").eq("job_id", job.id).maybeSingle(),   // * : profiles may not exist yet
    supabase.from("email_finder_feedback").select("email, outcome, created_by").eq("job_id", job.id).order("id"),
  ]) : [{ data: null }, { data: [] }];
  const search = (searchRes.data ?? null) as unknown as Search | null;
  const marks: Marks = new Map();
  for (const m of (markRes.data ?? []) as unknown as { email: string; outcome: Mark["outcome"] | "cleared"; created_by: string | null }[]) {
    if (m.outcome === "cleared") marks.delete(m.email);              // Undo: no mark again
    else marks.set(m.email, { outcome: m.outcome, auto: !m.created_by });
  }
  const [first, last] = job ? personOf(job, search) : ["", ""];
  const done = !!job && !active(job);
  // our data's pattern counts, only when there are guesses to score (kept for an hour)
  const global = done && items.some(unsure) ? await globalWeights(supabase) : null;
  const scores = scoresOf(items, marks, search, global, first, last);
  const profiles = profilesOf(search);

  return (
    <div className="space-y-4">
      {!online && <OfflineNote />}
      <div className="grid items-start gap-4 lg:grid-cols-[360px_minmax(0,1fr)]">
        <form action={findEmail} className={`${card} space-y-3 p-4`}>
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Find a person&apos;s email</h2>
            <p className="text-xs text-slate-500">The usual patterns on the company&apos;s domain are asked at its mail server. No email is sent.</p>
          </div>
          <label className="block space-y-1"><span className={label}>Company website or domain</span>
            <input name="site" required className={input} placeholder="shop.com.au" defaultValue={job ? (items[0]?.domain ?? "") : ""} />
          </label>
          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1"><span className={label}>First name</span>
              <input name="first" required className={input} placeholder="Jane" autoComplete="off" />
            </label>
            <label className="block space-y-1"><span className={label}>Last name</span>
              <input name="last" className={input} placeholder="Smith" autoComplete="off" />
            </label>
          </div>
          <FindCombos saved={saved} />
          <SubmitButton className={`${btnPrimary} w-full`} pendingText="Reading the website…">Find email</SubmitButton>
          <p className="text-[11px] text-slate-400">Asked 5 per connection. Use it by hand: the checker&apos;s IP is shared.</p>
        </form>

        <div className="space-y-4">
          {job ? (
            <div className={`${card} space-y-3 p-4`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-slate-900">{job.label.slice(FIND_PREFIX.length)}</div>
                <div className="flex items-center gap-2 text-xs text-slate-500"><JobPill s={job.status} />{when(job.created_at)}</div>
              </div>
              <Verdict job={job} items={items} search={search} marks={marks} scores={scores} />
              <ProfileLine search={search} />
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead><tr><th className={th}>#</th><th className={th}>Address</th><th className={th}>Score</th><th className={th}>Answer</th><th className={th}>Why</th></tr></thead>
                  <tbody>
                    {items.map((i) => (
                      <tr key={i.id} className={i.status === "verified" ? "bg-emerald-50/60" : ""}>
                        <td className={`${td} tabular-nums text-slate-400`}>{i.pos}</td>
                        <td className={`${td} font-mono`}>
                          {local(i.email || i.email_raw)}<span className="text-slate-400">@{(i.email || i.email_raw).split("@")[1]}</span>
                          <div className="font-sans text-[11px] text-slate-400">
                            {patternOf(local(i.email), first, last)}
                            {profiles.has(i.email) && <span className="ml-1.5 rounded bg-emerald-100 px-1 text-emerald-800">{profileText(profiles.get(i.email) ?? "")}</span>}
                          </div>
                        </td>
                        <td className={td}><Score v={scores.get(i.id)} /></td>
                        <td className={td}>
                          {i.checked_at || !active(job) ? <StatusBadge s={i.checked_at ? i.status : "not_checked"} tested /> : <span className="text-xs text-slate-400">waiting</span>}
                          {done && (unsure(i) || marks.has(i.email)) && <div className="mt-1"><MarkButtons job={job.id} email={i.email} pattern={patternOf(local(i.email), first, last)} m={marks.get(i.email)} /></div>}
                        </td>
                        <td className={`${td} max-w-xs`}><ReasonChip code={i.checked_at ? mainReason(i.reasons, i.status, false) : ""} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div className={`${card} p-4 text-sm text-slate-500`}>
              Type the website and the person&apos;s name. 13 patterns are asked (first.last@, first@, flast@ …). The
              domain&apos;s own pattern goes first when it is known (its website, our data, earlier finds, your marks).
            </div>
          )}

          {finds.length > 0 && (
            <div className={`${card} p-4`}>
              <div className={`${label} mb-2`}>Recent searches</div>
              <ul className="divide-y divide-slate-100">
                {finds.map((j) => (
                  <li key={j.id}>
                    <Link href={`/admin/emails?tab=find&job=${j.id}`} aria-current={j.id === jobId ? "page" : undefined}
                          className={`flex items-center justify-between gap-2 px-1 py-1.5 text-sm hover:bg-slate-50 ${j.id === jobId ? "font-semibold text-indigo-700" : "text-slate-700"}`}>
                      <span className="truncate">{j.label.slice(FIND_PREFIX.length)}</span>
                      <span className="flex shrink-0 items-center gap-2 text-xs text-slate-500">
                        {Number(j.counts?.verified ?? 0) > 0 && <span className="text-emerald-700">found</span>}
                        <JobPill s={j.status} />{when(j.created_at)}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
