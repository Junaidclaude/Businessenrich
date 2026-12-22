# ENGINE – PLAN (Phase 0)

> Approve hone par yahi text `engine/PLAN.md` mein likha jayega (pehla aur Phase 0 ka akela kaam). Phase A tab
> shuru hoga jab aap alag se "OK Phase A" bolenge.

## Context (kyon)
Abhi har kaam alag script se hota hai: `overture_collector.py` (sirf AU states), `loader/load_to_supabase.py`
(sirf ACT), aur `maps_scraper_full.py` (Excel output). Aap ek **ENGINE** chahte ho: ek menu jisme aap location
(country > state > cities/postcodes) aur keyword chuno, har location ka status dekho (Overture / Google), Overture
data us area ke liye download + load karo, aur baad mein Google data ko Overture ke saath merge aur enrich karo.
Pehle CLI menu, web admin baad mein.

## Phase 0 mein kya mila (read-only checks)

**1. Location files** `data/locations` mein NAHI hain: `D:\scrping\AU.xlsx`, `NZ.xlsx`, `US.xlsx` main folder mein hain.
Engine unhe wahin se padhega (pehle `data/locations/` dekhega, phir main folder). Agar aap move karwana chahte ho to
bolo: `docs/MOVES.md` mein likh kar move kar dunga. Main khud move nahi karunga.

Teeno files ka format ek hi hai (GeoNames): `country_code, postal_code, place_name, admin_name1, admin_code1,
admin_name2, admin_code2, admin_name3, admin_code3, latitude, longitude, accuracy`. AU aur NZ mein pehla column
`#` bhi hai. admin_name3/admin_code3 khali hain.

| | NZ | AU | US |
|---|---|---|---|
| Rows | 1,738 | 18,566 | 41,490 |
| Exact duplicate rows | 0 | 0 | 0 |
| Same (state, place, postcode) dobara | 0 | **7** (e.g. Perth TAS 7300, Jarra Creek QLD 4854: thode alag coordinates) | 0 |
| Bina state ke | **27** (Katikati, Waiouru …) | 0 | **511** (sab APO/FPO = US military post offices abroad) |
| Coordinates khali / 0 / range se bahar | 0 | 0 | 0 |
| Placeholder (ek hi point bahut baar) | chhote (max 7) | **147** Sydney PO-box postcodes 1xxx ek hi CBD point par; **46** rows (NT/WA/SA, postcode 0872) ek "central Australia" point par | **149** DC rows ek point par |
| Apne state ke bahar | – | **21**: Jervis Bay ACT ×3 (2540), Lord Howe NSW ×1, 0872 point par SA ×7 + WA ×10 | APO/FPO (South Pole lat −89.99 bhi), Marshall Islands (MH) ×2 |
| Postcode type | text | **number** for 18,077 rows (so `zfill(4)` needed: 800 → 0800) | text |
| State code | ajeeb codes (E7 = Auckland, G1 = Waikato, **TAS = Tasman**) | ACT, NSW … | TX, CA … |

- **NZ** ke liye state = `admin_name1` (Auckland, Nelson …), kyunki codes ka koi matlab nahi.
- **AU.xlsx ≠ au_postcodes.csv:** 18,566 vs 16,874 rows (ACT 173 vs 153). ACT ka Overture data `au_postcodes.csv`
  se bana tha. Engine aage AU.xlsx use karega; ACT tile wahi rahega.

**Proposed rules** (load se pehle report dikhaunga):
- US APO/FPO (511) + MH (2): load nahi honge, list report mein.
- AU ke 7 duplicates: pehli row rakhunga, doosri report mein.
- NZ ke 27 bina-state rows: sabse paas wali known location ka region bharunga, `coord_flag='state_filled'`.
- Placeholder / bahar wale points: store honge, lekin `coord_flag` lagega (`shared_point`, `outside_state`,
  `remote`) aur **bbox mein use nahi honge** (warna ek galat point se bbox bahut bada ho jata). AU ke liye
  `overture_collector.STATE_EXTENT` use hoga; NZ/US ke liye: state ke median point se doori > max(3 × p95, 200 km).

**2. Schema (`docs/supabase_schema.sql`):** `locations`, `keywords`, `tasks`, `business_merges`, `field_sources`,
`people`, `social_profiles` already hain aur kaam ke hain. **Kami:**
- Finished Overture tiles ki koi table nahi.
- Locations mein accuracy / coordinate flag nahi.
- Keyword profile (kai final categories + name words) ke liye jagah nahi (`keywords.final_category_id` sirf ek hai).
- Business kis location ka hai, iske liye koi link nahi (counts ke liye zaroori).
- Load / run ka log nahi (DB size after each load).

**3. Scripts:**
- `overture_collector.py` AU-specific hai (STATES, `au_postcodes.csv`, country = AU check). Engine isko **edit nahi
  karega**; `make_tiles`, `download_tile`, `tile_name`, `latest_release`, `free_gb`, `check_schema`,
  `load_categories`, aur cleaning helpers ko **import** karega, aur country/area wala hissa engine ka apna hoga.
- `loader/load_to_supabase.py`: `read_env`, `redact`, `Supa` (`upsert` / `rpc` / `count`), `business_row`,
  `field_source_rows`, `social_row` country-free hain → import (file unchanged; `__main__` guard hai).
- **Phase C risk:** `maps_scraper_full.py` ka email crawler browser User-Agents rotate karta hai (line 414, 532),
  SSL warnings band karta hai (line 412, `verify=verify`), robots.txt nahi dekhta, aur ek Chrome fallback hai.
  Aapke crawler rules ke saath ye sab mel nahi khaate. Phase C ki COPY mein ye `pilot_enrich.py` wale fetcher se
  badle jayenge (honest UA, robots.txt, 2 s, 15 s timeout, max 6 pages, SSL check on, no browser fallback).
  Google Maps wala Selenium part waisa hi rahega (wo aapka existing scraper hai; Phase C mein alag se OK lunga).

## Design (short)

```
engine/
  PLAN.md
  engine.py            # menu (plain input(), no new package)
  common.py            # paths, loader/.env se key (loader ka read_env), say/stop, redact
  locations.py         # xlsx padho, check report, locations table mein load (dry-run / apply)
  overture_area.py     # selection → bbox (+0.25°) → tiles → download (one at a time) → process → load
  status.py            # status table
  keyword_profile.py   # (A+) keyword → final category IDs + name words
  sql/engine_schema_1.sql   # aap khud Supabase mein chalaoge; main kabhi nahi chalaunga
  state/selection.json      # aakhri chuni hui location + keyword (git-ignored)
```

**Menu (har screen ke upar status table):**
```
ENGINE   selection: NZ > Nelson (11 postcodes)   keyword: (none)   Overture release: 2026-12-16.0
 Location            Overture            Google        Overture rows  Google rows  matched
 7010 Nelson         done 2026-12-16.0   not done            1,234            0         0
 ...
1 Choose location   2 Choose keyword   3 Status   4 Overture dry run   5 Overture download+load
6 Keyword profile   7 Load locations file   8 Check setup   0 Exit
```

**Overture flow** (user ka bataya hua tarika):
1. Selected rows (sirf woh jinka `coord_flag` OK hai) → min/max lat/lng + 0.25°.
2. Bbox ko collector ki tarah tiles mein kaatna (max 3.5 × 2.5°).
3. Jo tile us release ki finished tiles se poora ढका hai, wo skip.
4. Download one call at a time (`python -m overturemaps download …`), `.partial` → rename, `.done.json`.
5. Har finished tile `overture_tiles` table mein (release ke saath). Folder: `data/overture/overture_tiles/<release>/<COUNTRY>/`.
6. Process (DuckDB, local files only): border duplicates hatao, us country ke saare rows rakho, baaki
   `_not_in_area.parquet`. Category / business-like collector ke rule se. State = Overture region agar location
   states se match kare, warna nearest location ka. Har row ko **location_id**: pehle same country + postcode
   (kai ho to nearest), warna nearest location ≤ 50 km, warna khali.
7. Load (existing RPCs): businesses, field_sources, social_profiles. **Naye areas ke liye `source_records` nahi**:
   raw parquet PC par rehta hai. Load ke baad DB size dikhega aur `overture_area_runs` mein likha jayega.
8. "Overture done" = location ka point us release ki kisi finished tile ke andar hai.

**Google status** (tasks se, chune hue keyword ke liye): koi task 'collecting' = running; 'done'/'covered' = done;
warna not done. **Counts:** `businesses.location_id` se: Overture rows (source overture/both), Google rows
(google/both), matched (both).

## Tables to change: `engine/sql/engine_schema_1.sql` (aap chalaoge)
1. `locations` + `accuracy smallint`, `coord_flag text default ''`, `state_code text default ''`,
   `source_file text default ''`.
2. New `overture_tiles` (release, country, w, s, e, n, records, bytes, local_file, seconds, command, finished_at;
   unique release + bbox).
3. New `overture_area_runs` (release, country, selection jsonb, bbox, tile ids, local parquet path, rows in area,
   rows loaded, raw_in_db bool, db_size_mb_before/after, started/finished).
4. New `keyword_profiles` (keyword_id PK → keywords, final_category_ids text[], name_words text[],
   exclude_words text[], updated_at).
5. `business_keywords` + `match_via text default 'google_search'` ('google_search' | 'overture_category' | 'overture_name').
6. `businesses` + `location_id bigint references locations` + index.
7. Function `engine_location_status(country, state, keyword_id)` → one row per location with Overture done + release,
   Google status, 3 counts (fast, one call). Callable by service_role + authenticated (read-only).
8. RLS on new tables: authenticated may read, nobody writes through the API (same as the other tables).

## Risks
- **Supabase Free 500 MB.** ACT (21,614 rows) already makes the DB 134 MB (a lot of that is raw JSON + dead rows).
  Even without raw JSON, a whole AU / US load will not fit. Engine will estimate before every load (bytes per row from
  the NZ test) and **refuse** above 450 MB. Later we decide: only business-like rows, only keyword-matched rows, or a
  paid plan.
- Overture's NZ address format (region / postcode) is unknown yet. I'll check the real downloaded schema and values
  before deciding the state mapping (no guessing).
- Partly overlapping selections download a tile again (duplicates removed by id; only time/disk lost).
- Download ~3 min startup per call; big areas take hours (dry run shows the estimate first).
- Locations at a placeholder point (e.g. 147 Sydney PO boxes) get the wrong nearest-location counts; they're flagged.
- Jervis Bay (ACT 2540) is outside the ACT tile → it will show "Overture not done". That's correct.

## Phase A: exact steps (each step: test result dikhaunga)
1. Backup `.gitignore` to `_archive/backups_<date>/`, add `engine/state/`. Create `engine/` files (new files only).
2. Write `engine/sql/engine_schema_1.sql` → **you run it in Supabase**. `python engine/engine.py --check` (read-only)
   confirms tables/columns/function exist.
3. `python engine/locations.py --report` → `data/reports/locations_check.txt` (above issues, full lists). Dry run of the
   load (counts per country/state).
4. After your OK: `--apply` loads **NZ + AU** locations (US later, on demand, because of DB size). Upsert on
   (country, state, city, postcode): running it again creates no duplicates. Show DB size.
5. Menu + status table (read-only). Before any Overture load, all locations show "not done".
6. **ACT still works:** register the existing ACT tile (from its `.done.json`) in `overture_tiles`; set `location_id`
   for the 21,614 ACT businesses (update only that column). Status: ACT locations = done 2026-12-16.0 (except Jervis Bay),
   counts ≈ 21,614 in total. ACT `source_records` are not touched.
7. **NZ test area = Nelson region** (11 postcodes, small bbox → 1 tile). Dry run → download → process → show
   schema/values → load (no source_records) → DB size before/after → status shows Nelson done with counts. Run it a
   second time: 0 new rows, no duplicate.
8. Stop, show results, wait for OK.

**A+ (after A, before B):** keyword profile: search keyword text in `category_mapping_4.csv` (final_name + Google /
Overture category names) → candidate final IDs → you tick which ones → saved in `keyword_profiles` → "N Overture
rows match in this area" + rows tagged in `business_keywords` (match_via) → Google priority = locations with the most
matched Overture rows first.

**B (later, separate OK):** matching phone → unique domain → name ≤ 100 m; Google row survives; every merge in
`business_merges` (before-copies, undo). Toll-free/shared numbers are never matched by phone (AU 13xx/1300/1800, plus
NZ 0800/0508 and US 800/888… as the same idea; you confirm). Dry-run report first.
**C (later, separate OK):** `maps_scraper_engine.py` = COPY; original untouched.

## Rules followed
New files only (plus `.gitignore` with backup). Key only from `loader/.env`, never printed. Nothing in `web/` uses the
service key. No install (duckdb, openpyxl, pyarrow, overturemaps, requests already there). I never run SQL; schema
changes go to a file. A failure stops and shows the full error with the key blanked. `maps_scraper_full.py` is not touched.

## Verification (Phase A done when)
- `--check` passes after you run the SQL.
- Locations: counts match the report (NZ 1,738 − 0 skipped; AU 18,566 − 7 dup); second apply → 0 new.
- ACT status = done, ACT counts ≈ 21,614; Jervis Bay not done.
- Nelson: tile in `overture_tiles`, rows loaded, `source_records` count unchanged (21,614), DB size shown, second run no duplicates.
- The viewer (`web/`) still lists ACT + Nelson businesses.

## Hinglish summary
Phase 0 complete: files padhi, kuch nahi badla. Location files main folder mein hain. Unme kuch gadbad wali rows hain
(US military 511, AU 7 duplicate, NZ 27 bina region, placeholder points); unke rules upar hain. Schema mein 6 badlav
chahiye; SQL file aap chalaoge. Phase A: locations load, menu + status, ACT check, Nelson (NZ) test. Sabse bada risk
Supabase ka 500 MB limit hai.
