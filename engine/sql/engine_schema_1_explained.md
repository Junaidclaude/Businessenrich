# engine_schema_1.sql: kya badlega (simple Hinglish)

**Kaise chalana hai:** Supabase → SQL Editor → New query → poori `engine_schema_1.sql` paste karo → Run.
Do baar chalane se bhi koi nuksaan nahi hoga (har cheez "IF NOT EXISTS" se bani hai).

**Kya NAHI hota:** koi table drop nahi hoti, koi row delete ya update nahi hoti, aur purane columns waise hi rehte
hain. ACT ka data, `final_categories` aur `category_map` bilkul nahi chhue jaate.
(File mein "truncate" shabd sirf ek permission **wapas lene** ke liye hai: `revoke … truncate … from authenticated`,
yaani logged-in user nayi tables ko khaali nahi kar sakta. Yeh data delete karna nahi hai.)

## 6 badlav

1. **`locations` mein 4 naye columns:** `accuracy` (file ka accuracy number), `coord_flag` (khali = theek;
   warna `shared_point`, `outside_state`, `remote`, `state_filled`), `state_code` (file ka original code jaise NZ
   ka `E7`), aur `source_file` (`NZ.xlsx` waghera). Isse gadbad wale coordinates pehchaane ja sakte hain aur unhe
   download area (bbox) se bahar rakha ja sakta hai.
2. **Nayi table `overture_tiles`:** har finished Overture tile ki ek row (release, kone W/S/E/N, records, file ka
   path, kitna time laga). Engine isse decide karta hai: location ka point kisi finished tile ke andar hai to
   "Overture done".
3. **Nayi table `overture_area_runs`:** engine ki har Overture run ka log: kya chuna, kitni rows load hui, raw JSON
   database mein gaya ya nahi (naye areas mein **nahi**), aur **database size pehle/baad**.
4. **Nayi table `keyword_profiles`:** ek keyword ke saath kai final categories (jaise G0712, O0345) aur naam ke
   shabd (jaise "psycholog"). Isse Overture rows tag hongi aur Google ke liye priority banegi. (Phase A+ mein use hoga.)
5. **`business_keywords` mein naya column `match_via`:** business keyword se kaise juda: `google_search`
   (Google search se mila; purani rows ko yahi milta hai), `overture_category` ya `overture_name` (profile se tag hua).
6. **`businesses` mein naya column `location_id`:** business kis location (postcode/suburb) ka hai. Status table ke
   counts (Overture rows, Google rows, matched) isi se bante hain. Shuru mein khali rehta hai; engine baad mein bharega
   (sirf yahi ek column, aapki OK ke baad).

## 2 extra (zaroori helpers)

- **Function `engine_location_status(...)`:** sirf PADHTA hai. Ek call mein har location ka status deta hai:
  Overture done + release, Google (not done / running / done), aur teen counts.
- **Security:** teeno nayi tables par wahi rule jo baaki tables par hai: logged-in user sirf padh sakta hai; public
  API se koi likh nahi sakta. Engine aapke PC se service key se likhta hai (key sirf `loader/.env` mein hai).

## Chalane ke baad

`python engine/engine.py --check` chalao (sirf padhta hai). Wo batayega ki saari nayi cheezein mil gayi ya kuch missing hai.
