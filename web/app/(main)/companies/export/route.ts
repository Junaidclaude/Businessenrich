import { parseCompanyFilters } from "@/lib/companies";
import { applyFilters, order, realPeopleCount, selectFor, type CompanyRow } from "@/lib/companiesQuery";
import { EXPORT_MAX, csvResponse, exportClient, readAll, toCsv } from "@/lib/csv";

// GET /companies/export?<same filters as /companies>  ->  CSV (max 10,000 rows), read as the logged-in user.
type Row = CompanyRow & {
  address: string | null; postcode: string | null; other_phones: string[] | null; enrich_status: string | null;
  maps_url: string | null; final_category_id: string | null; category_item_id: string | null;
};

export async function GET(request: Request) {
  const c = await exportClient();
  if (c.error) return c.error;
  const sp = Object.fromEntries(new URL(request.url).searchParams);
  const f = parseCompanyFilters(sp);
  const sel = selectFor(f) + ", address, postcode, other_phones, enrich_status, maps_url, final_category_id, category_item_id, " +
              "email_best(email, status, score, business_match, match_score)";
  const { rows, error } = await readAll<Row>((from, to) =>
    order(realPeopleCount(applyFilters(c.supabase.from("businesses").select(sel), f)), f).range(from, to));
  if (error) return new Response("export failed: " + error, { status: 500 });

  // mailbox_tested: true only when a mailbox check said "accepted" for the best email (email_checks.smtp_result).
  // business_match / match_score (rules v6): how well the best email fits the company, apart from the score.
  // Do-not-contact addresses (no-reply, unsubscribed, complaint, do-not-contact list, hard bounce: email_check_7.sql)
  // are never exported: never send to them.
  const flagged = await readAll<{ business_id: number; email: string; raw_key: string; do_not_contact: boolean; smtp_result: string }>((from, to) =>
    c.supabase.from("email_checks").select("business_id, email, raw_key, do_not_contact, smtp_result").eq("is_current", true)
      .or("smtp_result.eq.accepted,do_not_contact.eq.true").order("id").range(from, to));
  if (flagged.error) return new Response("export failed: " + flagged.error, { status: 500 });
  const tested = new Set(flagged.rows.filter((x) => x.smtp_result === "accepted").map((x) => `${x.business_id} ${x.email}`));
  const stop = new Set(flagged.rows.filter((x) => x.do_not_contact).flatMap((x) => [x.email, x.raw_key]));
  const usable = (e: string) => !stop.has(e) && !stop.has(e.trim().toLowerCase());

  const header = ["id", "name", "business_category", "subcategory", "subcategory_id", "old_category_id", "google_category", "phone", "other_phones", "emails",
    "best_email", "email_status", "email_score", "mailbox_tested", "business_match", "match_score",
    "website", "domain", "address", "suburb", "state", "postcode", "country", "people", "facebook", "instagram",
    "linkedin", "x", "youtube", "rating", "reviews", "source", "website_visit", "maps_url"];
  const out = rows.map((r) => {
    const social = (p: string) => (r.social_profiles ?? []).find((s) => s.platform === p)?.url ?? "";
    const emails = [...new Set([r.email, ...(r.emails ?? [])].filter(Boolean))].filter((e) => usable(String(e)));
    const ci = r.category_items;
    const eb = r.email_best && r.email_best.status !== "none" ? r.email_best : null;   // email check result
    return [r.id, r.name, ci?.category_groups?.name ?? "", ci?.name ?? "", r.category_item_id ?? "", r.final_category_id ?? "", r.google_category ?? "", r.phone ?? "",
      r.other_phones ?? [], emails, eb && usable(eb.email) ? eb.email : "", eb?.status ?? "", eb ? eb.score : "",
      eb ? String(tested.has(`${r.id} ${eb.email}`)) : "", eb?.business_match ?? "", eb?.business_match ? eb.match_score ?? "" : "", r.website_url ?? "", r.domain ?? "", r.address ?? "", r.suburb ?? "", r.state ?? "",
      r.postcode ?? "", r.country ?? "", r.people?.[0]?.count ?? 0, social("facebook"), social("instagram"),
      social("linkedin"), social("x"), social("youtube"), r.rating ?? "", r.review_count ?? "", r.source,
      r.enrich_status ?? "", r.maps_url ?? ""];
  });
  if (rows.length >= EXPORT_MAX) out.push([`(stopped at ${EXPORT_MAX} rows: narrow the filters to export the rest)`]);
  return csvResponse("companies", toCsv(header, out));
}
