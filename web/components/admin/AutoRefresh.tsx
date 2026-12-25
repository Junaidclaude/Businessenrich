"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";

// Re-reads the page from the server every `seconds` (the data comes fresh from Supabase each time).
// The next refresh is only planned once the last one has rendered: a page that takes longer than `seconds` to render
// would otherwise be cancelled by the next refresh again and again, and the screen would never change.
export default function AutoRefresh({ seconds = 10 }: { seconds?: number }) {
  const router = useRouter();
  const [at, setAt] = useState<string>("");
  const [pending, startTransition] = useTransition();
  useEffect(() => {
    if (pending) return;                       // still rendering the last refresh: wait for it
    setAt(new Date().toLocaleTimeString());
    const t = setTimeout(() => startTransition(() => router.refresh()), seconds * 1000);
    return () => clearTimeout(t);
  }, [pending, router, seconds]);
  return (
    <span className="text-xs text-slate-400">
      auto-refresh every {seconds} s{at ? ` · last ${at}` : ""}{pending ? " · refreshing…" : ""}
    </span>
  );
}
