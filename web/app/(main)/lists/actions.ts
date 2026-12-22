"use server";

// Saved lists (like Apollo "Lists"). Everything runs as the LOGGED-IN USER (publishable key + login cookie), so the
// database rules (app_lists_1.sql) only ever let a user touch their OWN lists. Removing an item or deleting a list only
// changes the list tables: the company / person itself is never changed.
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { readPublicEnv } from "@/lib/env";
import { createClient } from "@/lib/supabase/server";
import { parseCompanyFilters } from "@/lib/companies";
import { applyFilters, idSelectFor } from "@/lib/companiesQuery";
import { parsePeopleFilters, peopleFilters, peopleSelect } from "@/lib/people";

const ADD_ALL_MAX = 5000;                 // "add all matching" stops here
type Kind = "companies" | "people";

async function userClient() {
  const { env, problem } = readPublicEnv();
  if (!env) throw new Error(problem ?? "configuration problem");
  const supabase = await createClient(env);
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) throw new Error("not logged in");
  return supabase;
}

const kindOf = (v: FormDataEntryValue | null): Kind => (v === "people" ? "people" : "companies");
const cleanName = (v: FormDataEntryValue | null) => String(v ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
const idList = (fd: FormData) =>
  [...new Set(fd.getAll("ids").map((v) => Number(v)).filter((n) => Number.isInteger(n) && n > 0))].slice(0, ADD_ALL_MAX);
/** only go back to our own list pages (never an outside address) */
function backTo(fd: FormData, kind: Kind) {
  const b = String(fd.get("back") ?? "");
  return /^\/(companies|people|lists)(\/|\?|$)/.test(b) ? b : `/${kind}`;
}
const withMsg = (url: string, msg: string) => url + (url.includes("?") ? "&" : "?") + "msg=" + encodeURIComponent(msg);

/** Add the ticked rows (or every row matching the current filters) to a list; makes the list first if a new name is given. */
export async function addToList(fd: FormData) {
  const kind = kindOf(fd.get("kind"));
  const back = backTo(fd, kind);
  let msg: string;
  try {
    const supabase = await userClient();

    // 1. which list
    let listId = Number(fd.get("list_id"));
    const newName = cleanName(fd.get("new_name"));
    let listName = "";
    if (newName) {
      const { data, error } = await supabase.from("lists").insert({ name: newName, kind }).select("id, name").single();
      if (error) throw new Error(error.message);
      listId = data.id; listName = data.name;
    } else {
      const { data, error } = await supabase.from("lists").select("id, name, kind").eq("id", listId).maybeSingle();
      if (error) throw new Error(error.message);
      if (!data) throw new Error("choose a list, or type a name for a new one");
      if (data.kind !== kind) throw new Error(`that list holds ${data.kind}, not ${kind}`);
      listName = data.name;
    }

    // 2. which rows
    let ids = idList(fd);
    if (fd.get("mode") === "all") {
      const sp = Object.fromEntries(new URLSearchParams(String(fd.get("query") ?? "")));
      ids = [];
      for (let from = 0; from < ADD_ALL_MAX; from += 1000) {
        const to = Math.min(from + 999, ADD_ALL_MAX - 1);
        const res = kind === "companies"
          ? await applyFilters(supabase.from("businesses").select(idSelectFor(parseCompanyFilters(sp))), parseCompanyFilters(sp)).order("id").range(from, to)
          : await peopleFilters(supabase.from("people").select(peopleSelect(parsePeopleFilters(sp))), parsePeopleFilters(sp)).range(from, to);
        if (res.error) throw new Error(res.error.message);
        const got = ((res.data ?? []) as { id: number }[]).map((r) => r.id);
        ids.push(...got);
        if (got.length < 1000) break;
      }
    }
    if (!ids.length) throw new Error("nothing selected: tick some rows first");

    // 3. add (rows already in the list are skipped, nothing is overwritten)
    const table = kind === "companies" ? "list_companies" : "list_people";
    const col = kind === "companies" ? "business_id" : "person_id";
    for (let i = 0; i < ids.length; i += 500) {
      const { error } = await supabase.from(table)
        .upsert(ids.slice(i, i + 500).map((id) => ({ list_id: listId, [col]: id })), { onConflict: `list_id,${col}`, ignoreDuplicates: true });
      if (error) throw new Error(error.message);
    }
    await supabase.from("lists").update({ updated_at: new Date().toISOString() }).eq("id", listId);
    msg = `Added ${ids.length.toLocaleString()} ${kind === "companies" ? "companies" : "people"} to “${listName}”` +
          (ids.length >= ADD_ALL_MAX ? ` (stopped at ${ADD_ALL_MAX.toLocaleString()})` : "");
  } catch (e) {
    msg = "Could not add to list: " + (e instanceof Error ? e.message : String(e));
  }
  revalidatePath("/lists");
  redirect(withMsg(back, msg));
}

/** Take the ticked rows out of the list (only the list link is removed). */
export async function removeFromList(fd: FormData) {
  const kind = kindOf(fd.get("kind"));
  const back = backTo(fd, kind);
  let msg: string;
  try {
    const supabase = await userClient();
    const listId = Number(fd.get("list_id_current"));
    const ids = idList(fd);
    if (!ids.length) throw new Error("nothing selected");
    const table = kind === "companies" ? "list_companies" : "list_people";
    const col = kind === "companies" ? "business_id" : "person_id";
    const { error } = await supabase.from(table).delete().eq("list_id", listId).in(col, ids);
    if (error) throw new Error(error.message);
    msg = `Removed ${ids.length} from the list`;
  } catch (e) {
    msg = "Could not remove: " + (e instanceof Error ? e.message : String(e));
  }
  revalidatePath("/lists");
  redirect(withMsg(back, msg));
}

export async function createList(fd: FormData) {
  let msg: string;
  try {
    const name = cleanName(fd.get("name"));
    if (!name) throw new Error("type a name");
    const supabase = await userClient();
    const { error } = await supabase.from("lists").insert({ name, kind: kindOf(fd.get("kind")), note: String(fd.get("note") ?? "").slice(0, 500) });
    if (error) throw new Error(error.message);
    msg = `List “${name}” created`;
  } catch (e) {
    msg = "Could not create the list: " + (e instanceof Error ? e.message : String(e));
  }
  revalidatePath("/lists");
  redirect(withMsg("/lists", msg));
}

export async function renameList(fd: FormData) {
  let msg: string;
  try {
    const name = cleanName(fd.get("name"));
    if (!name) throw new Error("type a name");
    const supabase = await userClient();
    const { error } = await supabase.from("lists").update({ name, updated_at: new Date().toISOString() }).eq("id", Number(fd.get("id")));
    if (error) throw new Error(error.message);
    msg = `Renamed to “${name}”`;
  } catch (e) {
    msg = "Could not rename: " + (e instanceof Error ? e.message : String(e));
  }
  revalidatePath("/lists");
  redirect(withMsg("/lists", msg));
}

/** Deletes the list and its item links only (the companies / people stay in the database). */
export async function deleteList(fd: FormData) {
  let msg: string;
  try {
    if (fd.get("confirm") !== "yes") throw new Error("tick the box to confirm");
    const supabase = await userClient();
    const { error } = await supabase.from("lists").delete().eq("id", Number(fd.get("id")));
    if (error) throw new Error(error.message);
    msg = "List deleted (the companies / people themselves are not touched)";
  } catch (e) {
    msg = "Could not delete: " + (e instanceof Error ? e.message : String(e));
  }
  revalidatePath("/lists");
  redirect(withMsg("/lists", msg));
}
