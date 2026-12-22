# PLAN V2: keyword-aware status, one business view, and an Apollo-style UI

Written 2026-12-22. Nothing in this plan has been built yet. Each phase stops and waits for your OK.

## 0. The product goal (short)

**"Apollo for local businesses."** One clean, searchable database of local businesses in AU, NZ and later the US.

- Each **company** row is merged from **Google Maps** (by keyword) and **Overture** (all places, every category).
- On each company: contact details (phones, emails written on its own website), **social links**, and **people**
  (names + roles, each with the page they were seen on).
- You can filter by keyword, category, location, "has email / phone / people", and build lists.
- The admin side decides **what to collect where**: which location, which keyword, Overture and/or Google. It shows
  clearly what is done and stops before the 400 MB database limit.

What we do NOT do, as in your rules: guess emails, fetch LinkedIn, log in to sites, or work around blocks.

## 1. The problem

| Source | How it covers a location | What "done" means |
|---|---|---|
| Overture | One download gives **every category** in the area | per **location** |
| Google | One search finds only **one keyword** ("mental health") | per **location × keyword** |

Today the status table has a single "Google done" per location. After the Phase C test, City, Gungahlin and Farrer
show "Google done", but that's only true for "mental health". A search for "dentist" there was never run.

## 2. The fix: data model

All the tables needed **already exist** in your schema, and most are still empty:

```
keywords (1) ──< tasks >── (1) locations           Google: one row per keyword × location
                 status: waiting | collecting | done | covered | failed
                 covered_by_id → the nearby task whose search already reached this location

keywords (1) ──< business_keywords >── (1) businesses     ONE keyword → MANY businesses
                 match_via: google_search | overture_category | overture_name     (one business → many keywords too)

keyword_profiles (keyword → final category ids + name words)   lets Overture rows count for a keyword
                                                               without any Google search

businesses (1) ──< people            names + roles + evidence page
businesses (1) ──< social_profiles   facebook / instagram / linkedin (URL only) / x / youtube
businesses (1) ──< field_sources     every value with its source (google / overture / website) and conflicts
businesses (1) ──< business_merges   merge history (auto / review / undone)
```

**Status rules:**
- **Overture** per location: done / not done (no change).
- **Google** per location **for the chosen keyword**:
  - **done**: this keyword was searched at this location.
  - **covered**: a search for the same keyword at a location ≤ 5 km away already reached it. This follows the
    reference `cover_km` idea; the radius is a setting.
  - **queued / running / failed / not done**.

**Counts per location, for the chosen keyword:**
- Overture rows (all) · Overture rows **matching the keyword** (via keyword_profiles)
- Google rows found by this keyword · merged ("both") · people · with email

**Backfill of what already exists** (no new scraping):
- "mental health" tasks **done** for City, Gungahlin and Farrer, and **covered** for their neighbours within 5 km.
- business_urls.xlsx has `search_postcode` / `search_place` on each row, so its searches become "mental health"
  tasks too (done), and its 2,749 businesses get business_keywords links.
- `location_stats.google_done_at` stays in the table but is no longer used for the status.

## 3. The fix: engine + admin

- `jobs` gets a **keyword** (required when Google is ticked). The worker runs Google per (location, keyword) using
  google_area.py, writes `tasks`, and marks neighbours as covered. Today the Google part of the worker is a stub.
- Admin → Locations: a **keyword picker** at the top. The columns become
  "Overture (all categories)" | "Google: <keyword>" | the counts above.
- Admin → **Keywords** page: add a keyword, choose its final categories and name words (the keyword profile), and
  see how many Overture rows already match it.

## 4. One business view: what to show

Based on your reference models (Organization, People, Place, SocialProfile, PlaceKeyword) and our schema:

| Block | Fields |
|---|---|
| Header | name, final category, Google category, org type (+ confidence), source badges (Google / Overture / both), business status |
| Contact | phones (main + other), emails (+ the page each was found on), website + domain, social icons |
| Location | address, suburb, state, postcode, map link, linked location, distance to the search point |
| Google listing | rating, review count, hours, price level, about, plus code, maps link, last seen |
| People | name, role, role text, evidence page (link), confidence; LinkedIn = link only |
| Found by | keywords (business_keywords): keyword, distance, position, date |
| Data quality | field_sources history, conflicts (both values), merge history with the merged Overture row |
| Enrichment | website visit status, pages read, date |

What's **not** in our data yet: first/last name split, seniority and a per-person email. Per-person email will only
ever be filled when the page itself shows it; we never guess. These are small additions (phase P2).

## 5. The Apollo-style UI

**Layout:** a fixed left **sidebar**, dark navy, icons + labels, always visible; this fixes "the nav bar does not
show everything". Light content area, dense tables, chips, sticky filter panel, Inter font.

**User pages:**
- **Companies**: left filter panel (keyword, final category, state / suburb, source, has email / phone /
  website / people, rating, enrich status); results table with a letter-avatar, name + domain, category, location,
  phone, emails, people count, social icons, source badges; column chooser; select rows; export CSV.
- **Company profile** (`/companies/[id]`): the blocks of section 4 in two columns.
- **People**: name, role, company, evidence link, filters by role words ("director", "psychologist" ...).

**Admin pages** (sidebar section "Admin"):
- **Dashboard**: totals per source, merged, people, emails, database size gauge (400 MB), engine online, last jobs.
- **Coverage**: the keyword-aware Locations page (section 3).
- **Jobs**: the existing page, plus the keyword.
- **Keywords**: new (section 3).
- **Review queue**: the 7 review pairs side by side → Accept / Reject. The web app only records the decision; the
  worker does the merge, because the web app never gets the secret key.
- **Conflicts**: field_sources conflicts per business.
- **Settings**: size limit (max 400), cover radius, search radius, zoom.

## 6. Phases (each one stops for your OK)

| Phase | What | Database change |
|---|---|---|
| **K1** | Keyword-aware status: SQL view/function, backfill tasks + business_keywords, admin Coverage page with the keyword picker | SQL file (additive) + data backfill |
| **K2** | Jobs with a keyword; the worker runs Google through google_area.py; covered marking | SQL file (additive) |
| **K3** | Keywords page + keyword profiles; Overture rows tagged per keyword | data only |
| **U1** | New layout + sidebar + Companies list + Company profile | none (read only) |
| **U2** | People page, export CSV, Dashboard | none |
| **U3** | Review queue, Conflicts, Settings (admin) | small SQL (review decision column) |
| **P2** | people first/last name + seniority words | SQL (additive) |

Safety rules stay the same: no deletes, back up first, dry run first, the 400 MB limit, secrets only in
engine/.env, the web app gets only the publishable key.
