"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import SubmitButton from "@/components/admin/SubmitButton";
import type { SavedFormat } from "@/lib/emailFinder";
import type { FindSettings as Settings, Pace } from "@/lib/findSettings";
import FindCombos from "../../emails/_parts/FindCombos";
import { saveFindSettings } from "../actions";

// People finder > Find email > Settings: a button and its popup, where everything a search does is set before a run
// (what to ask, the second check, learning, the mail server pacing). One Save (saveFindSettings). The popup is put on
// the page body, so it can sit next to the run buttons although they are in another form. Inputs of a switched-off
// part are only greyed (never disabled), so their values are kept when saved.

const num = "w-20 rounded-md border border-slate-200 bg-white px-2 py-1 text-sm tabular-nums";
const head = "text-[11px] font-semibold uppercase tracking-wider text-slate-500";
const check = "flex items-start gap-2 text-sm text-slate-700";

function PaceRow({ r }: { r?: Pace }) {
  return (
    <div className="flex flex-wrap items-center gap-2 py-1 text-sm text-slate-700">
      {r ? <><input type="hidden" name="p_provider" value={r.provider} /><span className="w-24 font-medium text-slate-900">{r.provider === "other" ? "Others" : r.provider}</span></>
        : <input name="p_provider" placeholder="new: Zoho" className={`${num} w-24`} autoComplete="off" />}
      <input name="p_per_batch" type="number" min={1} max={1000} defaultValue={r?.per_batch ?? ""} placeholder="no limit" className={num} aria-label="addresses" />
      <span>per</span>
      <input name="p_wait" type="number" min={1} max={1440} defaultValue={r?.wait_minutes ?? 15} className={num} aria-label="minutes" />
      <span>min · pause</span>
      <input name="p_pause" type="number" min={1} max={1440} defaultValue={r?.silent_pause_minutes ?? 30} className={num} aria-label="pause minutes" />
      <span>min after</span>
      <input name="p_silent_after" type="number" min={0} max={100} defaultValue={r?.silent_after ?? 3} className={num} aria-label="no answers" />
      <span>no answers</span>
    </div>
  );
}

export default function FindSettings({ s, paces, missing, saved, query }: {
  s: Settings; paces: Pace[]; missing: string; saved: SavedFormat[]; query: string;
}) {
  const [open, setOpen] = useState(false);
  const [ready, setReady] = useState(false);
  const [step2, setStep2] = useState(s.step2);
  const [learn, setLearn] = useState(s.learn_format);
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => setReady(true), []);
  useEffect(() => {
    if (open) box.current?.showModal(); else box.current?.close();
  }, [open]);

  const dialog = (
    <dialog ref={box} onClose={() => setOpen(false)} aria-label="Find email settings"
            className="m-auto w-[min(760px,95vw)] rounded-xl border border-slate-200 p-0 shadow-xl backdrop:bg-slate-900/40">
      <form action={saveFindSettings} className="max-h-[85vh] space-y-4 overflow-y-auto p-5">
        <input type="hidden" name="query" value={query} />
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">Find email settings</h2>
          <button type="button" onClick={() => setOpen(false)} className="px-2 text-lg leading-none text-slate-400 hover:text-slate-700" aria-label="close">×</button>
        </div>
        {missing && <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">{missing}</p>}

        <section className="space-y-2">
          <h3 className={head}>What to ask</h3>
          <FindCombos initial={s.combos} saved={saved} />
          <label className={check}>
            <input type="checkbox" name="only_needed" value="1" defaultChecked={s.only_needed} className="mt-1" />
            <span>Ask the mail server only what is needed<span className="block text-[11px] text-slate-500">The company&apos;s format when it is saved, the 3 most likely when its pattern is known, only the address with a public profile, none on an accept-all domain.</span></span>
          </label>
        </section>

        <section className="space-y-2 border-t border-slate-100 pt-3">
          <h3 className={head}>Second check (company formats)</h3>
          <label className={check}>
            <input type="checkbox" name="step2" value="1" checked={step2} onChange={(e) => setStep2(e.target.checked)} className="mt-1" />
            <span>When the company&apos;s format is refused, ask the addresses next to it</span>
          </label>
          <div className={`space-y-2 pl-6 ${step2 ? "" : "opacity-50"}`}>
            <label className="flex items-center gap-2 text-sm text-slate-700">
              at most <input name="step2_max" type="number" min={1} max={20} defaultValue={s.step2_max} className={num} /> addresses
            </label>
            <label className={check}>
              <input type="checkbox" name="middle_names" value="1" defaultChecked={s.middle_names} className="mt-1" />
              <span>Also with the middle parts of a long name<span className="block text-[11px] text-slate-500">Sam Lee Porter: sale@, lepo@ besides sapo@</span></span>
            </label>
          </div>
        </section>

        <section className="space-y-2 border-t border-slate-100 pt-3">
          <h3 className={head}>Third check</h3>
          <label className={check}>
            <input type="checkbox" name="step3" value="1" defaultChecked={s.step3} className="mt-1" />
            <span>When every address asked was refused, ask the other combinations too<span className="block text-[11px] text-slate-500">Only after a clear no from the mail server, never after no answer.</span></span>
          </label>
        </section>

        <section className="space-y-2 border-t border-slate-100 pt-3">
          <h3 className={head}>Learning</h3>
          <label className={check}>
            <input type="checkbox" name="learn_format" value="1" checked={learn} onChange={(e) => setLearn(e.target.checked)} className="mt-1" />
            <span>When a person&apos;s address is found at a company without a format, save that format for the company<span className="block text-[11px] text-slate-500">Only when the mail server said yes (not on an accept-all domain) or the address worked. A format you saved is never changed.</span></span>
          </label>
          <label className={`${check} pl-6 ${learn ? "" : "opacity-50"}`}>
            <input type="checkbox" name="learn_verified" value="1" defaultChecked={s.learn_verified} className="mt-1" />
            <span>Mark such a format verified</span>
          </label>
        </section>

        <section className="space-y-1 border-t border-slate-100 pt-3">
          <h3 className={head}>Mail server pacing</h3>
          <p className="text-[11px] text-slate-500">Per company domain. Its jobs wait (they do not fail) until it may be asked again.</p>
          {paces.map((r) => <PaceRow key={r.provider} r={r} />)}
          <PaceRow />
        </section>

        <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
          <button type="button" onClick={() => setOpen(false)} className="rounded-lg px-4 py-2 text-sm text-slate-600 hover:bg-slate-100">Cancel</button>
          <SubmitButton pendingText="Saving…" className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-900">Save</SubmitButton>
        </div>
      </form>
    </dialog>
  );

  const combos = s.combos.length || 13;
  return (
    <>
      <span className="text-xs text-slate-500">
        {combos} combinations · {s.only_needed ? "only what is needed" : "all"} · step 2 {s.step2 ? `up to ${s.step2_max}` : "off"} · step 3 {s.step3 ? "on" : "off"} · learning {s.learn_format ? "on" : "off"}
      </span>
      <button type="button" onClick={() => setOpen(true)}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50">
        ⚙ Settings
      </button>
      {ready && createPortal(dialog, document.body)}
    </>
  );
}
