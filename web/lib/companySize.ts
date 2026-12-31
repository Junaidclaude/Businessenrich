// How many people work at a company, as the People finder's LinkedIn source read it (engine/sql/people_find_3.sql):
// company_size = the size LinkedIn shows ("11-50 employees"), linkedin_members = the people LinkedIn lists for it.
export type CompanySize = { company_size?: string | null; linkedin_members?: number | null };

/** "11-50 employees · 37 on LinkedIn", or "" when the LinkedIn source has not read it */
export function sizeText(c: CompanySize): string {
  return [c.company_size || "", c.linkedin_members != null ? `${c.linkedin_members.toLocaleString()} on LinkedIn` : ""]
    .filter(Boolean).join(" · ");
}
