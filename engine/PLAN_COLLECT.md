# PLAN_COLLECT – keyword × place "Collect" page

Status 2026-12-23: **sirf plan + SQL + dry run.** Kuch run / apply nahi hua. `/admin/collect` page aapke OK ke baad banega.

Files:
- `engine/sql/collect_1.sql`: tables, views, functions (add-only, safe to run twice)
- `engine/sql/collect_3.sql`: flag hataya (har Overture place = done), keyword search function. (`collect_2_overture_flag.sql` wapas liya, kabhi nahi chala; backup `engine/state/backup/`.)
- `engine/collect_backfill.py`: dry run (sirf padhta hai)

## 1. Ek nazar me

```
 KEYWORD TREE (left)                         PLACES TREE (right)
 Category        (Google subcategory /       Country            (AU, NZ)
                  Overture level 1 / Own)     └ State            (NSW ...)
  └ Subcategory  (Google specific category /     └ Suburb/postcode (= one locations row)
                  Overture level 2)
     └ keyword   (keywords row, leaf)
            │                                       │
            └──────────────┐       ┌────────────────┘
                           ▼       ▼
                 tasks  (1 row = 1 keyword × 1 location)          ← Google ka EK sach
                 waiting / collecting / done / covered / failed / blocked / paused
                           │  collect_refresh()  (job ke baad + Refresh button)
                           ▼
        collect_summary (keyword × state counts)   collect_place_counts (state: locations, Overture done)
                           │
                           ▼
        collect_keyword_nodes()  collect_places()  collect_overture()  collect_footer()   → /admin/collect page

 OVERTURE (per location + release, keyword se alag):  location_stats + overture_tiles
        rule overture_status_of():  release set + point theek  → done
                                    release set → done (flag rule collect_3 me hata diya)
        keyword ke liye: keyword_location_stats.overture_rows (engine_tag_overture ke baad)
```

## 2. Rishte (relation): kya kahan se aata hai

| Cheez | Source (ek hi sach) | Naya? |
|---|---|---|
| Google keyword × location status | `tasks` (pehle se hai). Do naye status: `blocked`, `paused` | CHECK rule ek value zyada ke saath wapas banta hai |
| "done" vs "covered" | `tasks.status`: `done` = asli search; `covered` = nazdeek ki `done` search (`covered_by_id`, `covered_km`) | alag dikhte hain, kabhi jodte nahi |
| Keyword tree | `keywords` + `final_categories` se **nikala** (view `collect_keyword_tree`), koi naya row nahi | view |
| Priority | `keywords.priority` (1 low, 2 normal, 3 high) | pehle se |
| Paused keyword | `keywords.is_active = false` | pehle se |
| Places tree | `locations` (country > state > suburb/postcode) | pehle se |
| Overture done | `location_stats.overture_release` + rule `overture_status_of()` | function |
| Overture rows of a keyword | `keyword_location_stats.overture_rows` | pehle se |
| Counts (fast) | `collect_summary`, `collect_place_counts` | naye tables |
| Selection (ticks + radio) | `collect_selection` (1 row) | naya table |
| Engine online | `engine_heartbeat` | pehle se |
| Collectors collecting | `collectors.state = 'collecting'` + last_seen < 2 min | pehle se (abhi 0 rows) |

**Tree kaise banta hai** (live data: 2,945 keywords, sab `KEYWORD`, koi `parent_id` nahi):

| Keyword ki final category | Category | Subcategory | Kitne |
|---|---|---|---|
| Google *specific* (jaise "Agricultural cooperative") | Google subcategory ("Agriculture") | wahi specific category | 2,114 |
| Google *subcategory* / *primary* | khud wahi naam | – (keyword seedha category ke neeche) | 81 + 3 |
| Overture-added (`health_care > specialized_medical_facility > …`) | level 1 ("Health Care") | level 2, agar hierarchy ≥ 3 level ho | 746 |
| koi category nahi ("mental health") | "Own keywords" | – | 1 |

Screenshot jaisa hi: "Business Category" = Google subcategory, "Business Subcategory" = Google specific category, leaf = keyword.

## 3. Numbers ka matlab

- **Done % (keyword node)** = us node ki saari leaves ke `done` tasks ÷ (leaves × chuni hui places ki locations). Covered % alag column me.
- **To do (place node)** = chune hue active keywords × node ki locations − done − covered − paused. `failed` / `blocked` to-do me gine jaate hain (dobara chalne hain) aur alag bhi dikhte hain.
- **Nothing ticked = sab.** Keyword ticks places ke "To do" ko filter karte hain; place ticks keywords ke "Done %" ko.
- **Most important first:** saare active keywords × saari places. Order: `keywords.priority` desc, `locations.priority` desc.
  **Only what I pick:** sirf ticks.
- **Footer:** searches to do, collectors collecting now, engine online/offline, counts kab bane.

## 4. Speed

- Page par **koi recount nahi**. Country/state level `collect_summary` + `collect_place_counts` se padhta hai (chhote tables: sirf woh keyword × state rows jinke tasks hain).
- Sirf suburb/postcode level (ek state kholne par, ya search box) par live count, max 200 rows per page, index `tasks_location_status` ke saath.
- `collect_refresh()` poore tasks ek baar ginta hai (127k rows bhi seconds me), sirf badle rows likhta hai. Chalta hai: har job ke baad (worker, step 2) aur Refresh button se.
- Tree lazy: `collect_keyword_nodes('cat')`, `('sub', cat_key)`, `('kw', sub_key)`; `collect_places()`, `(country)`, `(country, state)`.

## 5. Kya MISSING / CONFLICT hai (honest)

1. **Pairs bahut zyada hain:** 2,945 active keywords × 20,297 locations ≈ **59.8 million** pairs. "To do" bhi ~59.8 M dikhega jab tak aap keywords pause na karo. Screenshot ka 127,264 purane collector ka hai (kam keywords / places). Locations abhi **20,297** hain, 40,000+ nahi.
2. **Purana tree design unused:** `keyword_types` me sirf `KEYWORD` hai; `keywords.parent_id` khaali hai. Main naye group rows nahi bana raha; tree `final_categories` se nikalta hai (ek sach). `parent_id` / `keyword_types` aage bhi unused rahenge.
3. **Google ke do purane "done":** `location_stats.google_done_at` (per location, purana) vs `tasks` (per keyword). Collect page **sirf `tasks`** use karega; `google_done_at` legacy hai.
4. **Worker abhi selection nahi padhta.** Worker jobs chalata hai (ek job = ek keyword). Do raaste:
   - (a) Collect page "Start" dabane par har chune keyword ke liye job banaye.
   - (b) Worker `collect_selection` se agla `waiting` task khud uthaye (purane collector jaisa).

   **Final (design, 2026-12-23): (b).** Team ke desktop apps queue se khud task uthayenge (neeche section 8).
5. **Overture match sirf tagged keywords ke liye:** `keyword_location_stats.overture_rows` sirf keyword 2 (139 businesses, 60 places) aur 290 ke liye hai. Baaki keywords "not tagged yet" dikhenge (0 nahi). Tag karne ke liye `engine_tag_overture` chahiye.
6. **Collectors table khaali** (0 rows), `collector_settings` me koi row nahi. Footer me "0 collectors" rahega; asli kaam worker (`engine_heartbeat`) karta hai.
7. ~~Overture flag~~ **hata diya (2026-12-23, aapka faisla: jitna data hai sab lo).** `collect_3.sql` ke baad har place jiska Overture release hai = done. Worker ka koi fix nahi chahiye.
8. Google done on Hmas Creswell / Wreck Bay / Sydney 1001: theek hai, koi alag rule nahi.

## 6. Backfill dry run (2026-12-23, `python engine/collect_backfill.py`)

Evidence: T = done task, J = engine Google job, B = `business_keywords` (google_search) jo usi task ko point kare, F = Google business ka `first_task_id`.

| Class | Pairs |
|---|---|
| confirmed (T + J/B/F) | 220 |
| task_only (sirf T) | 12 |
| evidence_only (evidence hai, done task nahi) | 0 |
| covered | 1,239 |
| waiting / collecting / failed | 0 |

- Sab pairs keyword #2 "mental health" ke hain. ACT: 23 done / 141 covered; NSW: 209 done / 1,098 covered.
- Sirf 1 pair engine job (J) se aaya. Baaki done tasks `keywords_backfill.py` ne `business_urls.xlsx` se banaye the, aur wahan keyword **"mental health" maan liya gaya tha** (file me keyword column nahi tha). Isse verify nahi kiya ja sakta.
- `business_keywords` ke 175 google_search rows ke paas `task_id` nahi hai (SA/QLD/VIC wale imported rows), isliye woh evidence nahi bane.
- `progress.txt`, `business_urls*.xlsx`, `data/imports/`: is PC par **nahi**. `progress.txt` (purane PC par `D:\scrping`) rows yaad rakhta hai, keyword × location pairs nahi.
- Nateeja: **koi naya pair "done" karne ka saboot nahi mila**; backfill ki zaroorat abhi nahi. Poori list: `data/reports/collect_backfill_dryrun_20261223.txt` (git-ignored).

## 7. Steps

1. ✅ Plan + `collect_1.sql` + dry run. (`collect_2_overture_flag.sql` wapas liya.)
   - ✅ `collect_1.sql` live chala (2026-12-23, `run_sql.py --apply`, 193.1 → 193.4 MB). Check: footer, trees, places, Overture sab mockup ke numbers se match. `collect_2_overture_flag.sql` abhi nahi chala.
2. ⏸ **Aapka OK:** SQL aap chalaoge. Phir main banaunga:
   - `/admin/collect` page (do lazy trees, radio, search box, footer, Refresh button, Overture panel for one keyword)
   - worker me job ke baad `collect_refresh()`
   - ~~worker ka flagged-location fix~~ (flag hata diya, zaroorat nahi)
   - faisla 4(a)/(b)
3. Baad me: keyword pause/priority buttons (`collect_set_keywords`), "Start collecting".
4. ✅ `/admin/collect` page ka code (2026-12-23, abhi commit/push NAHI):
   - `web/lib/collect.ts` (types), `web/app/admin/collect/actions.ts` (server actions, har ek admin check),
     `web/app/admin/collect/page.tsx`, `web/components/admin/CollectClient.tsx`, Sidebar me "Collect".
   - Check: typecheck pass; saari database calls API se same parameters ke saath chalayi, numbers sahi.
   - Login karke browser me dekhna baaki (aapka kaam).

## 8. Final design (2026-12-23)

Design (mockup): https://claude.ai/artifact/GWdu5G3RW3ChdYNXAQu5q9 (do boards: Collect page, aur "How tracking works").

**Google = team desktop apps (keyword × place, table `tasks`)**
- Har app ki apni collector key (DB me sirf hash, `collectors`). Service key kabhi app me nahi.
- App "next task" maangta hai → server `SKIP LOCKED` se ek `waiting` task deta hai, priority order me, aur 10 min ka lease (hold) lagata hai (`claim_token`, `lease_until`).
- Result aaya → task `done`, 5 km ke andar wale places `covered` (`engine_mark_covered`).
- App band / crash → lease khatam, task wapas `waiting`. Do apps ko kabhi same task nahi milta.
- "Agli baar kahan se start?" ka jawab: kuch yaad rakhne ki zaroorat nahi; queue hamesha agla not-done, not-covered, not-held task deti hai.

**Overture = aapka PC (place × release, table `locations` / `location_stats`)**
- Ek area (state / region) chuno → tiles download (har category ek saath) → har place ko uski row count.
- Flag nahi: release wala har place done, 0 rows ho tab bhi (`overture_status_of`, collect_3).
- Keyword ka Overture count = category mapping se tagging (`engine_tag_overture`). Untagged keyword = "not tagged yet", 0 nahi.
- "Agli baar kahan se start?" = is release ke liye jin places par Overture nahi hua. Aaj: NSW, 5,510 places baaki. Naya release = sab dobara.

**Page `/admin/collect` (mockup jaisa)**
- Upar: radio "Most important first" / "Only what I pick"; 5 number cards (keywords, places, searches to do, done · covered, Overture).
- Left: keyword tree (Category › Subcategory › keyword), Priority, Google bar (done + covered), To do. Row click = places table usi keyword ke liye.
- Right: places tree (Country › State › Suburb, suburbs lazy + search), Google bar, To do, Overture (done / businesses / keyword match).
- Neeche: Team apps panel (kaun kya search kar raha, done today, last seen) aur Overture panel (progress, "Next run starts here" + Start button).
- Footer: searches to do, apps collecting, engine status, counts updated, Refresh counts.

**Abhi nahi bana:** claim/lease SQL, team app, page ka code. Aapke OK aur `collect_1.sql` chalne ke baad.

## 9. Aapka feedback ke baad (2026-12-23)

- **Coverage page hataya.** Sidebar se nikala; `/admin/locations` ab `/admin/collect` par bhejta hai. Uska job wala kaam
  Collect ke "Run on your PC" panel me hai (Overture / Google / Both, ek state ya ticked suburbs, estimate → Create job).
  Hati files: `LocationsClient.tsx`, `CountryStateSelect.tsx`, `KeywordPicker.tsx`, `lib/keywords.ts` (git history me hain).
- **Design purane Collect jaisa:** ek card "What to collect" (radio, Updated · Refresh), neeche Keywords list, phir Places
  list (dono me search box), aakhri line me "searches to do · collectors · scope".
- **Ticks = filter:** keyword tick karo → Places list sirf un keywords ke liye ginti dikhati hai; place tick karo →
  Keywords list sirf un places ke liye. Kuch tick nahi = sab. "Only what I pick" me yahi ticks collect bhi hote hain.
  Ticks apne aap save hote hain (koi Save button nahi).
- **Complete** column = done + covered (gehra neela = done, halka = covered; mouse rakho to alag-alag number).
- **Flag hataya** (`collect_3.sql`, live chala 2026-12-23).

- **Priority (2026-12-23):** Keywords list me har row par dropdown High / Normal / Low / Paused. Category ya
  subcategory par chunoge to uske saare keywords par lagta hai (`collect_set_keywords`, admin-only). High pehle chalega
  (team apps ka queue isi order se lega); Paused = collect nahi hoga, kuch delete nahi hota. Alag-alag ho to "Mixed".
- **Businesses found (2026-12-23, `collect_4.sql`, live chala):** dono lists me naya column. Overture = businesses jinki
  category (`final_category_id`) us keyword ki category hai, ya jinhe `engine_tag_overture` ne us keyword se joda;
  Google = businesses jo us keyword ki Google search me mile (`business_keywords`). Ticks ke hisaab se ginti.
  Overture column ab sirf "kitne places ka Overture data aa gaya" dikhata hai (Overture per place hai, keyword nahi).

## 10. Categories (2026-12-23, `category_1.sql`, live chala)

- **Masla:** Google wali 2,800 rows me se kisi ke paas hamari category (`final_category_id`) nahi thi. 2,699 rows
  `business_urls.xlsx` se aayi thi (us file me category/address column hi nahi tha); ~100 asli Google run se aayi, jinke
  paas Google ki category text hai, par wo hamari category se juDi nahi thi.
- **Rule (Google data wali row, category khaali ho):** 1) search keyword ki apni category → 2) warna Google ki category
  text, map ke zariye (admin choice > google map > overture map > same name) → 3) warna own keyword ki default category.
  Overture ki di hui category kabhi nahi badalti. Har set ki hui value `field_sources` me (`note 'auto: …'`) likhi jaati
  hai, isliye admin baad me choice badle to sirf yahi rows update hoti hain.
- **Live result:** 64 Google rows ko category mili (pehle 0). 33 Google category texts ko abhi admin choice chahiye
  (jaise "Mental health service", "Medical clinic", "Non-profit organization"). 2,738 rows abhi khaali: zyada tar bina
  details wali; "mental health" keyword ki default category chunoge to wo bhar jaayengi.
- **Page:** `/admin/categories` (sidebar "Categories"): "Search keywords without their own category" (default chuno) +
  "Google categories" (Needs a choice / All, suggestions: Overture ne usi business ko kya diya + milte-julte naam, ya search).
  Save karte hi apply hota hai; "Apply again" button bhi hai.
- **Engine:** `google_area.py` har run ke aakhir me `apply_google_categories` chalata hai (backup:
  `engine/state/backup/google_area_before_category_1.py.bak`). Rows ka backup (pehle ki haalat):
  `engine/state/backup/businesses_category_before_category_1.csv` (2,802 rows, sab khaali the).

### 10b. Ek structure + nayi category (2026-12-23, `category_2.sql`, live chala)

- **Keyword = category:** har business category ek keyword hai (2,944). Sirf "mental health" aapka apna search word
  hai, category nahi. 128 non-business categories (Airport, School, Building …) ka keyword nahi, wo search nahi hoti.
- **Structure:** Main › Sub › Category. Google list (3 Main) + Overture list (13 Main) = 16 Main, 3,089 nodes
  (`category_tree`, page ke liye `category_tree_compact`, kyunki API ek baar me 1,000 rows hi deta hai).
- **Picker:** suggestion, ya search/browse karke "Use" (category, ya Main / Sub category), ya "+ New here" → nayi
  category us jagah banti hai (`add_category`: Main ke andar = Sub, Sub ke andar = Category; id agla G#### / O####,
  `decided_by 'user'`) aur uska keyword bhi ban jaata hai (priority Normal).
- **Suggestions theek kiye:** "similar name" ab shared word hai (mental, health …), letter-trigram nahi (us se
  "Mental health service" ko "Metal heat treating service" suggest hua tha). List 4 s → 0.8 s.

### 10c. Ek hi Main list (2026-12-23, `category_3.sql`, live chala)

- **16 → 13 Main:** Google ke 3 Main Overture ke Main me mile (`final_categories.tree_merged_into`): Retail → Shopping,
  Businesses and Services → Services and Business, Automotive and Transportation → Travel and Transportation.
- **83 Google Sub** ek Main ke neeche (`final_categories.tree_parent`): 1) jahan Overture apna group seedha us Sub se
  jodta hai, 2) warna jahan Overture uski zyada categories rakhta hai (kam se kam 2 vote, aadhe se zyada), 3) warna
  upar wala merge. Nateeja: Shopping 29, Services and Business 36, Travel and Transportation 14, Lifestyle Services 3
  (Beauty and Personal Care, Food Services, Pet Services and Pest Control), Community and Government 1 (Utility).
- **8 dohre Sub ek kiye:** Overture ke bina-category groups jo wahi Google Sub hain (Financial, Food Services, Home
  Service, Legal Services, Parking, Professional Service, Real Estate, Rental) ab ek hi node hain.
- **Dono pages ek structure:** `category_place()` → Categories page ka tree (`category_tree`) aur Collect ka keyword
  tree (`collect_keyword_tree` view) dono isi se banate hain. Collect ka top level 98 → 13. Saved ticks migrate kiye
  (wahi keywords ticked: mental health + adult dvd store).
- Kuch delete nahi hua; sirf 2 naye columns bhare. Wapas karna ho to dono columns khaali kar do.

### 10d. Poora automatic (2026-12-23, `category_4.sql`, live chala)

- **Koi choose nahi karta.** Har Google category text: 1) wahi category ho to wahi; 2) warna Google ke naam se NAYI
  category, sahi jagah: chhota naam mile to uske paas ("Child psychologist" → Psychologist ke paas), warna jis Sub me
  Overture ne yahi businesses rakhe, warna jis Sub me naam ke shabd fit hon (kam milne wala shabd zyada gina jaata hai;
  Overture ki poori list bhi), warna sahi Main me nayi Sub, warna nayi Main. Digits wale text (address) chhode jaate hain.
- Own search word ("mental health") ko default category tab milti hai jab keyword profile aur mile hue businesses ek hi
  category par sahmat hon → Behavioral or Mental Health Clinic.
- **Live result:** 24 nayi categories (zyada tar Health Care › Outpatient Care Facility), har ek ka keyword bhi bana;
  saare 2,800 Google businesses ko category mili (2,702 "mental health" default se, 100 Google category se). Bacha sirf
  "51 Ernest Cavanagh St …" (address).
- Har faisla `category_map` me (`mapping_version 'auto'`, `decided_by 'claude'`, `reason`); page par admin choice
  ab bhi jeet-ti hai. `google_area.py` har Google run ke baad `auto_categorize` chalata hai.
- Companies: "Google category" column ab default dikhta hai (Category ke bagal me); Category column sirf hamari category.
- Backup: `engine/state/backup/businesses_category_before_category_4.csv` (2,955 rows), `columns_before_category_4.tsx.bak`,
  `google_area_before_category_4.py.bak`.

### 10e. Do baar wale 4 naam ek kiye (2026-12-23, `category_7.sql`, live chala)

- Keywords 2,969 vs categories 3,097 ka hisaab: 128 categories business nahi (park, river, school…) → keyword jaan-boojh
  kar nahi; 3 keywords purane merged Google Mains par; 1 apna keyword (mental health). Aur 4 naam Google file me do baar
  the (Florist, Legal services, Chauffeur service, Natural goods store) → sirf ek copy ka keyword tha.
- Keyword wali copy rakhi (G1960, G1005, G0107, G1979); doosri copy ko `duplicate_of` (G1961, G1041, G0160, G2153).
  73 Overture businesses rakhi copy par shift; `category_map` ke rows bhi. Wahi badlav
  `data/categories/category_mapping_4.csv` me (`match_type duplicate`), taaki reload par wapas na aaye.
- Naya trigger `businesses_category_keeper`: koi business copy ki id ke saath likha jaye (jaise agla Overture load) to
  rakhi copy ki id mil jaati hai.
- **Live result:** tree 13 Main / 187 Sub / 2,893 Category = 3,093; koi naam do baar nahi; har business category ka keyword.
- Backup: `engine/state/backup/*_before_category_7.csv` (businesses 74, category_map 10, final_categories 8) aur
  `category_mapping_4_before_category_7.csv`.
