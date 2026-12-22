# Master business database: design (sirf design, koi code change nahi)

Date: 2026-12-22. Status: proposal only. Nothing has been changed, migrated, moved or deleted.

## 0. Maine kya padha

| File | Kya mila |
|---|---|
| `models 1.py` (email_extractor) | `GmbScrapingData` (har website domain ki ek row, `domain` required + unique), `Location`, `Organization`, `People` (Apollo) |
| `models 2.py` (gmb_collector) | `Place` (har Google listing ki ek row, `place_key` required + unique), `PlaceKeyword`, `Task`, `RefreshJob/Item`, `SocialProfile`, `CollectorSettings` |
| `maps_scraper_full.py` | Sirf Excel likhta hai (`write_excel`, `save`). Database mein kuch nahi likhta. |

**Important:** `results.py` (aur `emails.py`, `refresh.py`, `work.py`, `social.py`) is folder (D:\scrping) mein **nahi hain**.
Models ke comments hi batate hain ki `results.py` Place rows plain SQL se likhta hai, aur GmbScrapingData rows bhi
plain SQL se insert hoti hain. Isliye main koi asli INSERT statement check nahi kar paaya. Neeche section 1.2 mein ek
checklist hai: woh files mil jaayein to har INSERT ko usse check karna hai. Migration se **pehle** yeh step zaroori hai.

---

## 1. Place par naye columns

Master table = **`Place`** (gmb_collector). Wajah: `Place` mein website ke bina businesses bhi aa sakte hain.
`GmbScrapingData` mein `domain` required hai, isliye woh master nahi ban sakti; woh "website" table hi rahegi.

### 1.1 Columns

| Column | Type | DB default | Note |
|---|---|---|---|
| `source` | CharField(8): `google` / `overture` / `both` | `db_default='google'` | Purane raw SQL inserts column nahi bhejte, isliye unki rows apne aap `google` ban jaati hain. Bilkul sahi. |
| `overture_id` | CharField(64), `null=True` | **koi default nahi (NULL)** | Partial unique: `UniqueConstraint(fields=['overture_id'], condition=Q(overture_id__isnull=False), name='gmb_place_overture_id_uniq')`. `''` default **mat** dena, warna saari Google rows `''` par takra jaayengi. |
| `final_category` | ForeignKey → `FinalCategory`, `null=True`, `on_delete=PROTECT` | NULL | Neeche section 3 mein. Baad mein batches mein bharenge. |
| `enrich_status` | CharField(16) | `db_default=''` | `''` = abhi nahi dekha, `queued`, `ok`, `no_website`, `unreachable`, `blocked_robots`, `failed` |
| `other_phones` | ArrayField(CharField(64)), `null=True` | NULL | Doosre source ke extra numbers (Overture ke 2nd phone etc.) |
| `other_websites` | ArrayField(TextField), `null=True` | NULL | Extra websites (main `website_url` ke alawa) |
| `merged_into` | ForeignKey('self'), `null=True`, `on_delete=SET_NULL` | NULL | (extra, meri taraf se) merge ke baad purani Overture row isse survivor ki taraf point karti hai, delete nahi hoti |

Rule: **har naya column ya to nullable ho, ya `db_default` wala.** Tab koi INSERT jo yeh columns nahi bhejta,
fail nahi hoga. Nullable columns ko `db_default` ki zaroorat nahi, kyunki DB khud NULL daal deta hai.

`GmbScrapingData` par bhi ek column: `source` CharField(8) `db_default='google'`. Isse pata chalega ki website
pehli baar kis source se aayi.

### 1.2 Raw SQL inserts: kaun sa toot sakta hai

`results.py` mujhe nahi mila, isliye "yeh wala tootega" nahi bol sakta. Lekin INSERT sirf in cases mein tootega:

| Insert ka pattern | Naye columns ke baad | Kyun |
|---|---|---|
| `INSERT INTO gmb_collector_place (place_key, name, ...) VALUES ...` (column list ke saath) | **Theek chalega** | Naye columns nullable/db_default hain |
| `INSERT INTO gmb_collector_place VALUES (...)` (**column list ke bina**, sirf position se) | **TOOTEGA** | Column count badal jaata hai |
| `INSERT ... SELECT * FROM ...` ya code jo `SELECT *` ko position se padhta hai | **TOOTEGA / galat data** | Columns ki position badal jaati hai |
| `ON CONFLICT (place_key) DO UPDATE ...` | Theek | Target wahi hai |
| `ON CONFLICT DO NOTHING` (target ke bina) | Theek, lekin dhyan rahe | Ab yeh `overture_id` conflict ko bhi chupchap chhod dega. Google rows mein `overture_id` NULL hai, isliye asar nahi. |
| `UPDATE ... SET name=..., phone=...` (upsert) | Chalega, lekin merge ki hui row ka data Google se overwrite hoga | Isliye `FieldSource` (section 3) dono values rakhta hai |
| Koi insert jo `first_found_at` / `last_seen_at` nahi bhejta | **Pehle se** toot raha hota | Inka sirf Python default hai (`timezone.now`), DB default nahi. Naye design se koi farak nahi. |

**Checklist (results.py milne par):** search karo `INSERT INTO gmb_collector_place`, `INSERT INTO email_extractor_gmbscrapingdata`,
`SELECT *`, `VALUES (` jahan column list na ho, aur `ON CONFLICT`. Har match ko upar ki table se match karo.
Asli table names `python manage.py sqlmigrate` ya `\dt` se confirm karo; maine default Django naming maani hai.

---

## 2. Overture rows ka place_key aur merge

### 2.1 place_key
- Overture-only row: `place_key = 'overture:' + <overture id>`, aur `overture_id = <id>`, `source='overture'`.
- Google keys `0x...:0x...` jaise hote hain, isliye `overture:` prefix kabhi takrayega nahi. Unique rule bach jaata hai.
- Overture rows ke liye `details_status = 'n/a'` set karo, `maps_url = ''`. Warna collector inhe "details abhi nahi padhi"
  samajh kar Maps page kholne ki koshish kar sakta hai (results.py/work.py dekh kar confirm karna).

### 2.2 Same business, do rows → merge
**Survivor hamesha Google row hogi.** Wajah: collector `place_key` se upsert karta hai. Agar Google row hata di to
agli search usse naya bana degi aur duplicate wapas aa jaayega.

Matching order (`PlaceMatch` table mein likha jaata hai, section 3):

| Step | Rule | Auto merge? |
|---|---|---|
| 1. Phone | Number normalise karo (`+61...`, sirf digits). Match tabhi jab yeh number dono sources mein **sirf ek** business par ho, aur doori ≤ 2 km | Haan (high) |
| 2. Domain | `normalize_domain` ke baad same domain, `SHARED_DOMAINS` mein nahi, aur domain har source mein **sirf ek** place par ho (franchise / chain nahi) | Haan (high) |
| 3. Name + 100 m | Normalised naam similarity ≥ 0.85 **aur** doori ≤ 100 m | 0.92+ = auto, warna `review` |
| Kuch match nahi | Overture row alag rehti hai (`source='overture'`) | – |

Merge karne par (ek transaction mein):
1. Overture row ka `overture_id` NULL karo, `merged_into = google_row` set karo (row delete **nahi**).
2. Google row par `overture_id = <id>`, `source = 'both'`.
3. Overture ka extra phone/website `other_phones` / `other_websites` mein daalo, `FieldSource` mein bhi.
4. Overture row ke `BusinessPerson` / `SocialProfile` / `FieldSource` rows survivor par move karo.

Dono ids bach jaate hain: Google id `place_key` mein, Overture id `overture_id` mein (aur `SourceRecord` mein raw).

Ulta case: agar Overture import ke time Google row pehle se hai to nayi row banti hi nahi. Seedha Google row par
`overture_id` aur `source='both'` set hota hai.

Saari queries / pages mein `merged_into IS NULL` filter lagega, taaki merge hui rows dobara na gini jaayein.

---

## 3. Nayi tables

| Table | Columns (main) | Keys / note |
|---|---|---|
| **FinalCategory** | `final_id` (PK, `G0001` / `O0536`), `name`, `origin` (google_base / overture_added), `google_level`, `google_primary`, `google_subcategory`, `overture_hierarchy`, `is_business_like`, `duplicate_of` (FK self, null), `decided_by`, `is_active` | `category_ids.csv` ke IDs kabhi nahi badlenge; unused IDs `is_active=False` |
| **CategoryMap** | `source` (google/overture), `source_id` (G-id, Overture rows ke liye khali), `source_category` (text), `source_level`, `final` (FK), `match_type`, `confidence`, `decided_by`, `reason`, `mapping_version` (jaise `2026-12-22_v2`) | Unique (`source`, `source_category`, `mapping_version`). `category_mapping_2.csv` se load (pehle decide karo: roll-up wali `_2` ya `_3` version). `Place.category` text → `lower(name)` se Google row → `final`. |
| **BusinessPerson** | `place` (FK Place), `website` (FK GmbScrapingData, null), `name`, `role` (default `'unknown'`), `email` (null), `email_label` (`published` / `inferred`), `evidence_url`, `source` (website_crawl / overture / staff / apollo), `confidence` (high/medium/low), `found_at`, `people` (FK People, null) | Unique (`place`, lower(`name`), coalesce(`email`,'')). Role tabhi `owner` jab page par likha ho. Crawler sirf `published` likhta hai; `inferred` sirf alag, manually approved step se, aur kabhi "published" ki tarah nahi dikhega. `People` (Apollo) ko reuse nahi kiya kyunki usme `organization` required hai. |
| **FieldSource** | `place` (FK), `field` (phone / website / address / category / name / email ...), `value`, `source` (google / overture / website_crawl / staff), `source_id` (place_key / overture id / URL), `collected_at`, `is_current` (bool) | Index (`place`, `field`). Har source ki value yahan rehti hai; `Place` par sirf "best" value. |
| **SourceRecord** (raw) | `source`, `source_id`, `release` (jaise `2026-09-23.0`), `place` (FK, null), `raw` (JSON), `content_hash`, `fetched_at` | Unique (`source`, `source_id`, `release`). **Haan, rakhna chahiye**: Overture har mahine nayi release deta hai, ids kabhi kabhi badalte hain, aur dobara match / audit / license attribution ke liye original row chahiye. Google ke liye optional; shuru mein sirf Overture. |
| **PlaceMatch** (extra, meri taraf se) | `google_place`, `overture_place`, `method` (phone/domain/name_geo), `score`, `distance_m`, `status` (auto / review / accepted / rejected), `decided_by`, `decided_at` | Merge ka record. Galat merge ko wapas kholne ke kaam aata hai. |

---

## 4. Social profiles aur LinkedIn

- Abhi `SocialProfile.business` → `GmbScrapingData` **required** hai. Overture rows ke paas aksar website nahi hoti, lekin
  Facebook link hota hai.
- Badlav (migration C):
  - `business` ko `null=True` karo (sirf NOT NULL hatana hai, purane inserts chalte rahenge).
  - Naya `place` FK (Place, null). Check constraint: `business` ya `place` mein se kam se kam ek hona chahiye.
  - Partial unique (`place`, `platform`, `handle`) jahan `place` not null (purana unique waisa hi).
  - `source` CharField `db_default='website'` (website / overture / staff).
- **LinkedIn company URL**: `SocialProfile` row, `platform='linkedin'`, `url` canonical `https://www.linkedin.com/company/<handle>`.
  Sirf URL save hoga, jo business ki apni website ya Overture data mein likha mila ho.
  - LinkedIn page kabhi **fetch / scrape nahi** hoga. Crawler ke liye `linkedin.com` "do not follow" list mein rahe
    (yeh pehle se `SHARED_DOMAINS` mein hai).
  - Kisi insaan ka `/in/...` link sirf tab, jab business ki site par us insaan ke saath likha ho. Woh `BusinessPerson.evidence_url`
    ke saath rakho, naam ka guess nahi.
- `Organization.linkedin_url` (Apollo) waisa hi rahega, usse nahi chhedenge.

---

## 5. Migration plan (safe order)

| # | Step | Collector par asar |
|---|---|---|
| 0 | **Backup**: poori DB ka `pg_dump -Fc` + ek copy DB par restore karke test. Code (`results.py`, `emails.py`, `refresh.py`, `work.py`, models) ki copy. Row counts note karo (Place, GmbScrapingData, SocialProfile). | – |
| 1 | `results.py` aur baaki raw SQL ko section 1.2 ki checklist se check karo. Positional insert mile to **pehle** usme column list jodo (alag, chhota change). | – |
| 2 | Migration A: sirf nayi tables (FinalCategory, CategoryMap, BusinessPerson, FieldSource, SourceRecord, PlaceMatch). | Koi nahi |
| 3 | Categories load (management command, CSV se). Count check: FinalCategory = category_ids ke active IDs. | Koi nahi |
| 4 | Migration B: Place / GmbScrapingData par naye columns (nullable / db_default). Postgres 11+ mein constant default wala column bina table rewrite ke turant judta hai. `overture_id` unique index aur `final_category` index `AddIndexConcurrently` se (`atomic = False`), taaki table lock na ho. Collectors ko pause karke kam traffic ke time chalao (`CollectorSettings.all_paused`). | Kuch second |
| 5 | 1–2 din dekho: nayi Google rows `source='google'` aa rahi hain, errors nahi. | – |
| 6 | `final_category` backfill, 1,000 rows ke batches mein. | Koi nahi |
| 7 | Overture **pilot** (sirf Canberra): pehle `SourceRecord`, phir dry-run match report (kitne phone / domain / name merges, kitne review), phir import. Non-business categories skip. | Koi nahi |
| 8 | `PlaceMatch` mein `review` wale haath se check karo. | – |
| 9 | Migration C: SocialProfile badlav. | Koi nahi |
| 10 | Baad mein (optional): results.py insert ke time `final_category` set kare, pages par `source` filter. | Code change, alag se |

Rollback: har step ulta ho sakta hai. Overture rows `source='overture'` / `place_key LIKE 'overture:%'` se pehchani jaati
hain, naye columns drop ho sakte hain, aur sabse aakhir mein backup hai.

---

## 6. Risks

1. **Positional INSERT ya `SELECT *`** results.py mein ho to Place ke naye columns se tootega (step 1 isi liye hai).
2. **Counts badal jaayenge**: jo pages / stats Place ko "Google listings" maan kar ginte hain, ab Overture rows bhi ginenge. `source` aur `merged_into IS NULL` filter lagana hoga.
3. **Collector Overture rows ko kholne ki koshish kare** (details_status khali, maps_url khali): `details_status='n/a'` se bachao, aur work.py / refresh.py se confirm karo.
4. **Email queue flood**: Overture websites `GmbScrapingData` mein `email_checking_status` NULL ke saath aayengi to `email_extr_gmb_unchecked` index se seedha email finder / Apollo queue mein chali jaayengi. Pehle decide karo: hold (`email_checking_status='hold_overture'`) ya chhote batches.
5. **Galat merge**: shared phone (head office, call centre), franchise domain, ek building mein do similar naam. Isliye uniqueness checks, `PlaceMatch` record, aur `review` status hai.
6. **`overture_id` mein `''`**: agar kahin `''` likh diya to unique toot jaayega. Hamesha NULL use karo.
7. **Overture ids badalna** (har release mein kuch). `SourceRecord.release` rakho aur har release par dobara match karo.
8. **Table lock** index banate time: concurrent index aur kam traffic ka time.
9. **Upsert overwrite**: results.py merge hui row ka naam / phone Google value se badal dega. Chalega, kyunki `FieldSource` dono values rakhta hai.
10. **Category mapping version**: `category_mapping.csv` / `_2` / aage `_3`. `mapping_version` rakho, warna pata nahi chalega kaunsi mapping lagi.
11. **Privacy / legal**: `BusinessPerson` mein personal data hai. Sirf published info rakho, evidence URL ke saath. Australian Privacy Act aur Spam Act dhyan mein rahein. Overture data ki license / attribution terms bhi check karke `SourceRecord` ke saath rakho.
12. **Do jagah business data** (`Place` aur `GmbScrapingData`): ek website ke kai Place ho sakte hain (`website` FK). Emails website par rehte hain, log (BusinessPerson) Place par. Pages banate waqt yeh join dhyan se karna hoga.
