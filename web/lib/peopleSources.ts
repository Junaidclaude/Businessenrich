// Admin > People finder: where a company's people can be found. The same list as engine/people_sources (one Python
// module per source); a new source = a module there + one line here + the source check in SQL.
//   runsOn  server = the server's cron runs it (engine/people_find.py --serve), works with the PC off
//           pc     = your PC runs it (engine/people_find.py --linkedin): it needs your own LinkedIn login
//   country "" = any company, else only companies of that country (the government registers)
//   needs   the engine/.env key it needs (a free API key from that register)

export type PeopleSource = {
  key: string; label: string; how: "website" | "linkedin" | "register"; runsOn: "server" | "pc"; country: string;
  needs: string; gives: string;
};

export const PEOPLE_SOURCES: PeopleSource[] = [
  { key: "website", label: "Company website", how: "website", runsOn: "server", country: "", needs: "",
    gives: "names + titles from its team / about / contact pages" },
  { key: "linkedin", label: "LinkedIn company page", how: "linkedin", runsOn: "pc", country: "", needs: "",
    gives: "names + titles from the company's People tab, with your LinkedIn login on your PC" },
  { key: "register_nz", label: "New Zealand: Companies Office", how: "register", runsOn: "server", country: "NZ",
    needs: "NZBN_API_KEY", gives: "the company's current directors" },
  { key: "register_au_abn", label: "Australia: ABN register", how: "register", runsOn: "server", country: "AU",
    needs: "ABN_LOOKUP_GUID", gives: "the owner of a sole trader (companies: the register lists no people)" },
  { key: "register_uk", label: "United Kingdom: Companies House", how: "register", runsOn: "server", country: "UK",
    needs: "UK_COMPANIES_HOUSE_KEY", gives: "the company's current directors and secretary" },
];

export const sourceOf = (key: string) => PEOPLE_SOURCES.find((s) => s.key === key);

/** people.source -> short label */
export const SAVED_SOURCE: Record<string, string> = {
  website_crawl: "Website", linkedin: "LinkedIn", register_nz: "NZ register", register_au_abn: "ABN register",
  register_uk: "Companies House", overture: "Overture", google: "Google", staff: "Added by hand",
};

export const MAX_CHOICES = [25, 100, 500, 1000, 5000];
/** LinkedIn goes slowly (engine/people_find.py LINKEDIN_*): one company every 1-2 minutes, at most 20 in 24 hours */
export const LINKEDIN_CHOICES = [5, 10, 20];
export const LINKEDIN_DAY_MAX = 20;
