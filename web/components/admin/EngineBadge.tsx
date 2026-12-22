import type { SupabaseClient } from "@supabase/supabase-js";
import { ONLINE_SECONDS } from "@/lib/admin";

type Beat = { worker_name: string; last_seen: string; state: string; current_job_id: number | null; message: string };

// "engine online / offline" from the worker heartbeat (online = seen in the last 60 seconds).
export default async function EngineBadge({ supabase }: { supabase: SupabaseClient }) {
  const { data, error } = await supabase.from("engine_heartbeat").select("worker_name, last_seen, state, current_job_id, message")
    .order("last_seen", { ascending: false }).limit(5);
  if (error) return <span className="rounded bg-red-100 px-2 py-1 text-xs text-red-800">heartbeat: {error.message}</span>;
  const beats = (data ?? []) as Beat[];
  const now = Date.now();
  const online = beats.filter((b) => b.state !== "stopped" && now - new Date(b.last_seen).getTime() < ONLINE_SECONDS * 1000);
  const last = beats[0];
  const ago = last ? Math.round((now - new Date(last.last_seen).getTime()) / 1000) : null;
  return online.length ? (
    <span className="rounded bg-green-100 px-2 py-1 text-xs text-green-800" title={online.map((b) => b.message).join(" | ")}>
      ● engine online ({online[0].worker_name}: {online[0].state}{online[0].current_job_id ? `, job ${online[0].current_job_id}` : ""})
    </span>
  ) : (
    <span className="rounded bg-slate-200 px-2 py-1 text-xs text-slate-700"
          title="Queued jobs wait until the worker runs on your PC: python engine/worker.py">
      ○ engine offline{ago !== null ? ` (last seen ${ago < 120 ? `${ago} s` : `${Math.round(ago / 60)} min`} ago)` : " (never seen)"}
      {" "}- queued jobs wait
    </span>
  );
}
