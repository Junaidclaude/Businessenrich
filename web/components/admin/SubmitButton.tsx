"use client";

import { useFormStatus } from "react-dom";

/** a submit button that turns into "…" while its form's server action runs (so nobody clicks twice) */
export default function SubmitButton({ children, pendingText = "Working…", className = "", disabled = false, name, value, formAction, title }: {
  children: React.ReactNode; pendingText?: string; className?: string; disabled?: boolean; name?: string; value?: string;
  formAction?: (fd: FormData) => Promise<void>; title?: string;
}) {
  const { pending, data } = useFormStatus();
  // all buttons of the form are disabled while it runs; only the one that was clicked shows the spinner
  const mine = pending && (!name || !data || data.get(name) === value);
  return (
    <button type="submit" disabled={pending || disabled} name={name} value={value} formAction={formAction} title={title}
            className={className} aria-busy={mine}>
      {mine ? <><span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden="true" />{pendingText}</> : children}
    </button>
  );
}
