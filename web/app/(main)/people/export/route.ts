import { parsePeopleFilters, peopleFilters, peopleSelect, type PersonRow } from "@/lib/people";
import { EXPORT_MAX, csvResponse, exportClient, readAll, toCsv } from "@/lib/csv";

// GET /people/export?<same filters as /people>  ->  CSV (max 10,000 rows), read as the logged-in user.
export async function GET(request: Request) {
  const c = await exportClient();
  if (c.error) return c.error;
  const f = parsePeopleFilters(Object.fromEntries(new URL(request.url).searchParams));
  const { rows, error } = await readAll<PersonRow>((from, to) =>
    peopleFilters(c.supabase.from("people").select(peopleSelect(f)), f).range(from, to));
  if (error) return new Response("export failed: " + error, { status: 500 });

  const header = ["person_id", "name", "prefix", "first_name", "last_name", "title", "seniority", "is_person", "role", "role_text", "email", "email_label", "linkedin_url", "evidence_url",
    "source", "confidence", "company_id", "company", "company_website", "company_phone", "suburb", "state", "country", "found_at"];
  const out = rows.map((p) => {
    const b = p.businesses;
    return [p.id, p.name, p.prefix, p.first_name, p.last_name, p.title, p.seniority, p.is_person ? "yes" : "no", p.role ?? "", p.role_text ?? "", p.email ?? "", p.email_label ?? "", p.linkedin_url ?? "",
      p.evidence_url ?? "", p.source ?? "", p.confidence ?? "", b?.id ?? "", b?.name ?? "", b?.website_url ?? "",
      b?.phone ?? "", b?.suburb ?? "", b?.state ?? "", b?.country ?? "", p.found_at ?? ""];
  });
  if (rows.length >= EXPORT_MAX) out.push([`(stopped at ${EXPORT_MAX} rows: narrow the filters to export the rest)`]);
  return csvResponse("people", toCsv(header, out));
}
