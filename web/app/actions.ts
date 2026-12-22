"use server";

import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";

export async function signOut() {
  const { env } = readPublicEnv();
  if (env) {
    const supabase = await createClient(env);
    await supabase.auth.signOut();
  }
  redirect("/login");
}
