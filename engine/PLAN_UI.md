# Phase U: Admin UI + job queue (design, simple Hinglish)

Status: **SQL aur plan ready. Pages aur worker aapki OK ke baad banenge.**

## Architecture

```
Browser (web/ admin pages)  <-->  Supabase (tables + rules)  <-->  Worker on your PC (engine/worker.py)
  - status padhta hai              - jobs, job_locations,           - har 10 s naya job dekhta hai
  - job banata hai                   location_stats ...             - Overture download / process / load
  - pause / cancel                 - RLS: sirf admins likh sakte    - progress + heartbeat likhta hai
```
- Web app **kabhi** scraper ya Overture nahi chalata. Woh sirf status padhta hai aur job ki row banata hai.
- Web mein sirf **publishable key** (aur login). Secret key sirf aapke PC par, **`engine/.env`** mein (naya; git ise
  ignore karta hai, check kiya). Engine ab `loader/.env` nahi, `engine/.env` padhega. Main `engine/.env.example`
  banaunga; asli file aap bharoge.

## SQL: `engine/sql/engine_jobs.sql` (aap chalaoge)

Add-only hai, do baar chalana safe hai. Koi DROP / DELETE / TRUNCATE nahi, purane columns nahi badle. Tables:

1. **`admins`:** kaun admin hai (sirf user_id). Har user sirf apni row dekh sakta hai. Khud ko admin banane wali
   ek line file ke end mein comment mein hai; apna login email daal kar chalao.
2. **`engine_settings`:** ek hi row. Admin badal sakta hai: size limit (**400 MB se upar set hi nahi ho sakti**),
   tile size, margin, poll seconds. Estimate ke numbers bhi yahan hain (worker real load ke baad update karega).
3. **`jobs`:** browser se bana har kaam: type (overture / google / both), keyword, selection, status
   (queued / running / paused / cancelled / done / failed), progress (x of y locations, tiles), error, times,
   aur DB size pehle/baad. Web sirf `queued` job bana sakta hai aur sirf pause / cancel / resume kar sakta hai.
   Running/done/failed sirf worker likhta hai (ek trigger yeh rule pakka karta hai).
4. **`job_locations`:** job ki har location ki ek row: Overture status, Google status, counts, error. Resume isi se
   hota hai: jo location done hai woh dobara nahi chalti.
5. **`engine_heartbeat`:** worker har kuch second mein "main zinda hoon" likhta hai. 60 s se purana = **offline** badge.
6. **`location_stats` + view `location_status`:** har location ki ek tayyar row: Overture done + release, Google
   (not done / queued / running / done), Overture rows, Google rows, matched. View sirf locations ⟷ location_stats
   ka 1:1 join hai (koi bhaari count har page par nahi), isliye 40,000+ locations par bhi tez rahega. Indexes:
   (country, state, postcode, city) aur city name search.

Extra functions: `is_admin()`, `engine_claim_job()` (do worker kabhi ek hi job nahi le sakte: row lock + SKIP LOCKED),
`engine_selection_summary()` (estimate ke liye selection ka bbox aur counts). Triggers: job banne / chalne par location
par "queued / running" ka nishaan; cancel karne par job ki khuli locations band.

**Note:** `on delete cascade` sirf ek niyam hai: agar kabhi koi job delete ho to uski job_locations bhi chali jaayengi.
Yeh khud kuch delete nahi karta.

## ACT counts ka sawal: ab hal
Pichhli baar maine poocha tha ki ACT businesses mein `location_id` bharun ya nahi. **Ab zaroorat nahi:** counts
`location_stats` mein rahenge. Worker ACT ka parquet (aapke PC par) padh kar har business ko location se jodega aur
sirf `location_stats` likhega. **ACT ki businesses rows bilkul nahi badlengi.** Naye areas (Nelson) ki nayi rows mein
`location_id` load ke waqt hi aa jayega.

## Web pages (same Next.js + login, koi naya package nahi)
- **/admin/locations:** filters (country, state, Overture status, Google status, search city/postcode), server-side
  paging (50), checkbox, "is page ke sab" aur **"is filter ke sab (N)"** select.
- **Run panel:** keyword/profile + action (Overture / Google / both) → **ESTIMATE:** locations, bbox (+margin, flagged
  points bahar), tiles needed vs already done, time (**estimate** likha hoga), expected DB badhaav, aur "400 MB se neeche
  rahega?". Upar jaata ho to button **band**. Confirm ke baad job + job_locations bante hain.
- **/admin/jobs:** queue, progress (x / y), errors, Pause / Cancel / Resume, engine online/offline badge, har 10 s refresh.
- Admin na ho to: "Aapke paas access nahi hai" wala dostana message. Home page par admin ke liye link.

**Estimate kaise:** bbox `engine_selection_summary` se; tiles us bbox ko 3.5 × 2.5 mein kaat kar (collector jaisa),
aur jo tile us release ki finished tiles se poora dhaka hai woh "already done". Rows = (location count) × (us country
ki done locations ka average, warna setting ka 120) → MB = rows × `est_mb_per_1000_rows`. Yeh sirf andaaza hai; **asli
pahra worker par hai** (neeche).

## Worker (`engine/worker.py`)
1. Har `poll_seconds` par heartbeat likhe; `engine_claim_job` se sabse purana queued job le.
2. Job ki locations → bbox → tiles; collector ke `download_tile` se ek-ek tile (resume-safe: `.done.json`), har tile
   `overture_tiles` mein.
3. Process (DuckDB, local) → har row ko location se jodo (postcode, warna nearest ≤ 50 km).
4. **Load se pehle size check:** asli rows × MB per row + abhi ka DB size > 400 MB → load nahi, job `failed` with reason.
   DB size pehle aur baad job mein likha jayega. Naye areas mein raw JSON (source_records) nahi jaata.
5. Load: sirf **naye ya badle** rows bheje jayenge (dobara chalane par dead-row space na bane).
6. `location_stats` + `job_locations` update; har location ke baad Pause/Cancel check (dekhte hi ruk jaata hai; agla
   resume wahin se).
7. Google part: stub, `google_status = 'not_implemented'` (phase C mein banega).
8. Error aaye: job `failed`, poora error text (key blank karke) job mein + console par.
- ACT ke liye ek baar ka chhota kaam: existing ACT tile ko `overture_tiles` mein register karna + ACT counts
  `location_stats` mein (koi download nahi, ACT rows unchanged).

## Test (pages ke baad)
1. Nelson (13 locations) aur ACT UI mein select → estimate dekho → job banao → worker chalao → status
   queued → running → done.
2. ACT: Overture done 2026-12-16.0 + counts (Jervis Bay ke 3 not done: tile ke bahar).
3. Proof: `businesses` (ACT 21,614 + Nelson), `source_records` 21,614 unchanged, `business_merges` 0, kuch delete nahi.

## Risks
- **Supabase Free 500 MB:** abhi 146 MB. Pura NZ/AU fit nahi hoga; estimate + worker check rokenge.
- Estimate ka rows-per-location andaaza galat ho sakta hai (shehar vs gaon); worker ka asli check hi final hai.
- Worker band ho to job `running` hi dikhega; badge "offline" batayega. Dobara chalane par worker apna purana job resume karega.
- SQL is computer par test nahi ho saka (Postgres nahi hai); `engine.py --check` batayega kya missing hai.

## Aapko karna hai
1. `engine/sql/engine_jobs.sql` Supabase SQL editor mein chalao.
2. File ke end wali comment line se khud ko admin banao (apna login email daal kar).
3. Plan padh kar OK bolo → main pages + worker banaunga, `engine/.env.example` dunga, aap `engine/.env` bharoge.
