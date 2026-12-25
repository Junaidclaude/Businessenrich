import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import EngineBadge from "@/components/admin/EngineBadge";
import JobsView, { type Job, type JL } from "@/components/admin/JobsView";

export const dynamic = "force-dynamic";

export default async function AdminJobs({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { env } = readPublicEnv();
  const supabase = await createClient(env!); // the layout already checked env, login and admin
  const sp = await searchParams;
  const openId = Number(Array.isArray(sp.job) ? sp.job[0] : sp.job) || null;

  const { data, error } = await supabase.from("jobs").select("*").order("id", { ascending: false }).limit(50);
  const jobs = (data ?? []) as Job[];
  let jl: JL[] = [];
  let jlError = "";
  if (openId) {
    const r = await supabase.from("job_locations")
      .select("location_id, overture_status, google_status, overture_rows, google_rows, error, locations(country, state, city, postcode)")
      .eq("job_id", openId).order("location_id").limit(500);
    jl = (r.data ?? []) as unknown as JL[];
    jlError = r.error?.message ?? "";
  }

  return <JobsView jobs={jobs} jl={jl} jlError={jlError} openId={openId} error={error?.message ?? ""}
                   engine={<EngineBadge supabase={supabase} />} />;
}
