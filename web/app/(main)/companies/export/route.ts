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
  const sel = selectFor(f) + ", address, postcode, other_phones, enrich_status, maps_url, final_category_id, category_item_id";
  const { rows, error } = await readAll<Row>((from, to) =>
    order(realPeopleCount(applyFilters(c.supabase.from("businesses").select(sel), f)), f).range(from, to));
  if (error) return new Response("export failed: " + error, { status: 500 });

  const header = ["id", "name", "business_category", "subcategory", "subcategory_id", "old_category_id", "google_category", "phone", "other_phones", "emails",
    "website", "domain", "address", "suburb", "state", "postcode", "country", "people", "facebook", "instagram",
    "linkedin", "x", "youtube", "rating", "reviews", "source", "website_visit", "maps_url"];
  const out = rows.map((r) => {
    const social = (p: string) => (r.social_profiles ?? []).find((s) => s.platform === p)?.url ?? "";
    const emails = [...new Set([r.email, ...(r.emails ?? [])].filter(Boolean))];
    const ci = r.category_items;
    return [r.id, r.name, ci?.category_groups?.name ?? "", ci?.name ?? "", r.category_item_id ?? "", r.final_category_id ?? "", r.google_category ?? "", r.phone ?? "",
      r.other_phones ?? [], emails, r.website_url ?? "", r.domain ?? "", r.address ?? "", r.suburb ?? "", r.state ?? "",
      r.postcode ?? "", r.country ?? "", r.people?.[0]?.count ?? 0, social("facebook"), social("instagram"),
      social("linkedin"), social("x"), social("youtube"), r.rating ?? "", r.review_count ?? "", r.source,
      r.enrich_status ?? "", r.maps_url ?? ""];
  });
  if (rows.length >= EXPORT_MAX) out.push([`(stopped at ${EXPORT_MAX} rows: narrow the filters to export the rest)`]);
  return csvResponse("companies", toCsv(header, out));
}
