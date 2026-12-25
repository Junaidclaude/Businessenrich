"use client";

import { useEffect, useState } from "react";
import { useFormStatus } from "react-dom";

// Small client pieces of the Jobs page: the Pause / Resume / Cancel buttons (Cancel asks first) and times shown in
// the browser's own time zone (the server would use its own zone).

const TONE: Record<string, string> = {
  neutral: "border-slate-300 text-slate-700 hover:bg-slate-50",
  good: "border-emerald-300 text-emerald-800 hover:bg-emerald-50",
  danger: "border-red-200 text-red-700 hover:bg-red-50",
};

function Submit({ label, tone, confirmText }: { label: string; tone: keyof typeof TONE; confirmText?: string }) {
  const { pending } = useFormStatus();
  return (
    <button
      disabled={pending}
      onClick={(e) => { if (confirmText && !window.confirm(confirmText)) e.preventDefault(); }}
      className={`rounded-md border bg-white px-2.5 py-1 text-xs font-medium transition disabled:opacity-50 ${TONE[tone]}`}>
      {pending ? "…" : label}
    </button>
  );
}

export function JobButton({ action, id, status, label, tone = "neutral", confirmText }: {
  action: (formData: FormData) => Promise<void>; id: number; status: string; label: string;
  tone?: keyof typeof TONE; confirmText?: string;
}) {
  return (
    <form action={action}>
      <input type="hidden" name="id" value={id} />
      <input type="hidden" name="status" value={status} />
      <Submit label={label} tone={tone} confirmText={confirmText} />
    </form>
  );
}

export function LocalTime({ iso, withDate = true }: { iso: string | null; withDate?: boolean }) {
  const [text, setText] = useState("");
  useEffect(() => {
    if (!iso) return;
    const d = new Date(iso);
    setText(d.toLocaleString(undefined, withDate
      ? { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }
      : { hour: "2-digit", minute: "2-digit" }));
  }, [iso, withDate]);
  if (!iso) return <span className="text-slate-400">—</span>;
  return <time dateTime={iso} title={iso}>{text || "\u00a0"}</time>;
}
