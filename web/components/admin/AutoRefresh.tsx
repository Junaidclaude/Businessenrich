"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

// Re-reads the page from the server every `seconds` (the data comes fresh from Supabase each time).
export default function AutoRefresh({ seconds = 10 }: { seconds?: number }) {
  const router = useRouter();
  const [at, setAt] = useState<string>("");
  useEffect(() => {
    setAt(new Date().toLocaleTimeString());
    const t = setInterval(() => { router.refresh(); setAt(new Date().toLocaleTimeString()); }, seconds * 1000);
    return () => clearInterval(t);
  }, [router, seconds]);
  return <span className="text-xs text-slate-400">auto-refresh every {seconds} s{at ? ` · last ${at}` : ""}</span>;
}
