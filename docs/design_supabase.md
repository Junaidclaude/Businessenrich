# Naya Supabase database: design (sirf design)

Date: 2026-12-22. File: `supabase_schema.sql`. Kisi database se connect nahi kiya, koi data load nahi kiya.

> **UNTESTED:** is computer par Postgres (ya Docker) installed nahi hai, isliye SQL kahin chala kar test nahi hua.
> Pehli baar ek **khali, naye** Supabase project ke SQL editor mein chalana. Error aaye to poora error text sambhal kar rakhna.

Blueprint: `models 1.py`, `models 2.py` (purane Django models, ab Django use nahi hoga) aur `design_master_db.md`.
Category data `category_mapping_3.csv` jaise columns se aayega. Note: ab ek **`_4`** version bhi hai (`_3` jaisa hi,
bas G0198 "Bus and coach company" ka business flag theek kiya hai), isliye load karte waqt `_4` use karna behtar hai.

---

## Tables, ek ek karke

### Categories
| Table | Kya hai |
|---|---|
| `final_categories` | Har final category ki ek row (3,095 + reserved unused IDs). ID (`G0001`, `O0536`) kabhi nahi badalti, `category_ids.csv` se aati hai. `is_business_like`, kahan se aayi (`origin`), aur `duplicate_of` yahan hain. Jo ID ab use nahi hoti, uska `is_active = false`. |
| `category_map` | Har Google row aur har Overture category kis final category par jaati hai. `category_mapping_*.csv` ki rows, `mapping_version` ke saath (jaise `2026-12-22_v4`), taaki pata rahe kaunsi mapping lagi thi. |

### Google collector ki tables
| Table | Kya hai |
|---|---|
| `locations` | Kahan search karna hai: country, state, city, postcode, district, lat/lng, priority (1 low, 2 normal, 3 high). Location ek hi baar aa sakti hai. |
| `keyword_types` | Keyword record kis type ka hai: `KEYWORD` (jo search hota hai) ya group (`INDUSTRY`). Keywords dalne se pehle iski 2 starter rows chahiye (file ke end mein likhi hain, abhi chalayi nahi). |
| `keywords` | Kya search karna hai, groups ke tree mein (`parent_id`). Ek keyword ek hi baar (lower case). Optional `final_category_id`: keyword kis category ke liye hai. |
| `collectors` | Har installed collector app. Sirf key ka **hash** rakha hai, asli key kabhi nahi. Hash aur IP logged-in users ko bhi nahi dikhte. |
| `tasks` | Ek keyword × ek location = ek task (waiting → collecting → done / covered / failed), lease aur claim token ke saath. |
| `priority_locations` | Kisi keyword ki "pehle yahan search karo" list. |
| `collector_settings` | Ek hi row (id = 1): zoom, cover km, batch, rest, email workers, shared domains list (yalwa / localize123 bhi jode). |

### Master data
| Table | Kya hai |
|---|---|
| `websites` | Har website domain ki ek row (purana `GmbScrapingData`): emails (sirf site par likhe hue), email check status, website live/down, HTTP status, org_type, ABN, apollo_status. Ek chain ki saari branches ek hi website row share karti hain. |
| `businesses` | **Master table.** Har business ki ek row, chahe Google ne dhundha ho ya Overture ne. `source` = `google` / `overture` / `both`, `google_place_key`, `overture_id`, naam, category (Google, Overture, aur `final_category_id`), saare contact (phone, `phone_e164`, other_phones, email, emails, website, domain, other_websites), address, lat/lng, Google details (rating, hours, about, status), org_type, ABN, `enrich_status`, aur `merged_into_id`. Check rule: `source` hamesha ids se match karega (jaise `both` = dono ids bhare). |
| `business_keywords` | Kaun kaun se keywords ki search mein yeh business mila (purana `PlaceKeyword`). |

### Data kahan se aaya
| Table | Kya hai |
|---|---|
| `source_records` | Har source ki **original raw row** (JSON), release ke saath (Overture `2026-09-23.0`). Isse dobara match, check aur license attribution ho sakta hai. |
| `field_sources` | Kaunsi value kis source se aayi: jaise phone Google se ek, Overture se doosra. Saari values yahan rehti hain; `businesses` mein sirf chuni hui (`is_current = true`). |

### Log aur social
| Table | Kya hai |
|---|---|
| `people` | Business ke log: naam, role (`unknown` jab tak page par owner/director na likha ho), `role_text` (page ke asli shabd), email, `email_label` (`published` / `inferred`), `evidence_url`, source, confidence. Rule: email hai to label zaroori; `published` hai to evidence URL zaroori. Hamara crawler sirf `published` likhega, kabhi guess nahi. |
| `social_profiles` | Facebook, Instagram, LinkedIn, X ... ka URL aur handle, business ya website se juda. LinkedIn: `platform = 'linkedin'`, company page = `kind = 'company'`. **Sirf URL**, LinkedIn kabhi fetch / scrape nahi hoga. |

### Merge
| Table | Kya hai |
|---|---|
| `business_merges` | Har merge ka record: survivor (Google row), merged row (Overture row), method (phone / domain / name_geo / manual), score, doori, status (review / auto / accepted / rejected / undone), dono rows ki **pehle ki copy** aur kaunsi rows move hui. Isse merge wapas khula ja sakta hai (undo). |

Merge kaise kaam karega (purane design jaisa): survivor hamesha Google row. Overture row delete nahi hoti, uska
`merged_into_id` set hota hai aur woh apna `overture_id` rakhti hai. `overture_id` sirf "chalu" rows (`merged_into_id IS NULL`)
mein unique hai, isliye undo karna aasaan hai. Ab `overture:` prefix ki zaroorat nahi, kyunki Google aur Overture ke ids
alag columns mein hain. Saari queries mein `merged_into_id IS NULL` lagana hai.

---

## Indexes (search fast karne ke liye)
- **Phone:** `businesses.phone_e164`, aur `other_phones` (GIN).
- **Domain:** `businesses.domain`, `websites.domain` (unique).
- **Location:** `businesses.geog` aur `locations.geog` (PostGIS, "100 m ke andar" jaisi search), `state + postcode`, `suburb`.
- **Naam:** trigram index (pg_trgm), naam se milte-julte businesses dhundhne aur name + 100 m match ke liye.
- Collector ki queues: open tasks, lease, collector, aur bina check hui websites.

## Security (Row Level Security)
- Har table par RLS on hai. **Sirf logged-in users padh sakte hain** (`authenticated`). Bina login (`anon`) kuch nahi dikhta.
- Public API se koi likh nahi sakta. Likhna sirf server-side code se hoga jo Supabase ki **service role key** use karta hai.
- Files mein koi key, password ya project URL nahi hai. Service role key ko `.env` jaisi file mein rakho, git mein nahi.
- **Zaroori:** collector app logon ke apne computers par chalta hai. Service role key wahan **kabhi mat dena**, warna
  koi bhi poora database badal sakta hai. Collectors apni collector key se ek server function (Supabase Edge Function)
  ko data bhejein; woh function key ka hash `collectors` table se check karke likhe. Yeh function abhi design mein nahi hai.

## Jaan-boojh kar chhoda (baad mein jod sakte hain)
- Apollo ki `Organization` / `People` tables (sirf `websites.apollo_status` rakha hai).
- `RefreshJob` / `RefreshItem` (records dobara padhne ka kaam): collector ko zaroorat ho to agle version mein.
- Staff ke liye likhne ki RLS policies (edit / override): jab staff pages banenge tab.

## Aage ke steps (sab aapki permission se)
1. Schema ko test karna: ek khali Supabase project mein chalana, ya is computer par local test (iske liye kuch install karna padega, jaise PGlite; pehle poochhunga).
2. Phir loader script: categories → Google data → Overture pilot (Canberra) → merge dry-run report.
