import { isAdmin } from "@/lib/admin";
import { csvResponse, exportClient, readAll, toCsv } from "@/lib/csv";
import { ITEM_SELECT, mailboxTested, mainReason, reasonText, type VerifyItem } from "@/lib/emailCheck";

// GET /admin/emails/jobs/12/export -> CSV of a verified list (admins only; read as the logged-in user, RLS).
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const c = await exportClient();
  if (c.error) return c.error;
  if (!(await isAdmin(c.supabase))) return new Response("admins only", { status: 403 });
  const id = Number.parseInt((await params).id, 10);
  if (!Number.isInteger(id) || id <= 0) return new Response("unknown list", { status: 404 });
  const { data: job } = await c.supabase.from("email_verify_jobs").select("id, label").eq("id", id).maybeSingle();
  if (!job) return new Response("list not found", { status: 404 });
  const { rows, error } = await readAll<VerifyItem>((from, to) =>
    c.supabase.from("email_verify_items").select(ITEM_SELECT).eq("job_id", id).order("pos").range(from, to));
  if (error) return new Response("export failed: " + error, { status: 500 });
  // mailbox_tested: true only when a mail server confirmed the mailbox (reason mailbox_ok). mailbox_check: what our
  // own mail server check answered (accepted / rejected / catch_all / unknown / no_connect / blocked = our IP refused /
  // not_probed = not asked from our IP; not tested = it did not run).
  // business_match / match_score: only for a row with a company or website (rules v6, apart from the score).
  const header = ["email_as_given", "email", "status", "score", "mailbox_tested", "mailbox_check", "business_match", "match_score",
    "main_reason", "all_reasons", "type", "free_email", "domain", "mail_server", "typo_suggestion", "company", "website",
    "in_your_database", "checked_at"];
  const out = rows.map((r) => [r.email_raw, r.email, r.status, r.status === "pending" ? "" : r.score,
    r.status === "pending" ? "" : String(mailboxTested(r.reasons)), r.status === "pending" ? "" : r.smtp_result || "not tested",
    r.business_match ?? "", r.business_match ? r.match_score : "", reasonText(mainReason(r.reasons, r.status, !!(r.company || r.website))),
    r.reasons.map(reasonText), r.kind, r.is_free ? "yes" : "no", r.domain, r.mx_provider || r.dns_status, r.suggestion, r.company, r.website,
    r.in_db ? r.in_db_note : "", r.checked_at ?? ""]);
  const name = String(job.label || `list_${id}`).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 40) || `list_${id}`;
  return csvResponse(`verified_${name}`, toCsv(header, out));
}
