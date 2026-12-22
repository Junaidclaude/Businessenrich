# File moves (2026-12-22)

The folder was tidied. No file was deleted or renamed; only locations changed.
Script backups from before the path changes: `_archive/backups_2026-12-22/`.

## Old path -> new path

| Old path | New path |
|---|---|
| `overture_collector.py` | `scripts/overture_collector.py` |
| `build_categories.py` | `scripts/build_categories.py` |
| `analyze_places.py` | `scripts/analyze_places.py` |
| `pilot_enrich.py` | `scripts/pilot_enrich.py` |
| `kitchen_candidates.py` | `scripts/kitchen_candidates.py` |
| `inspect_places.py` | `scripts/inspect_places.py` |
| `google-business-profile-categories.csv` | `data/categories/google-business-profile-categories.csv` |
| `category_ids.csv` | `data/categories/category_ids.csv` |
| `category_overrides.csv` | `data/categories/category_overrides.csv` |
| `category_mapping.csv` | `data/categories/category_mapping.csv` |
| `category_mapping_2.csv` | `data/categories/category_mapping_2.csv` |
| `category_mapping_3.csv` | `data/categories/category_mapping_3.csv` |
| `category_mapping_4.csv` | `data/categories/category_mapping_4.csv` |
| `final_categories_clean.xlsx` | `data/categories/final_categories_clean.xlsx` |
| `final_categories_clean_2.xlsx` | `data/categories/final_categories_clean_2.xlsx` |
| `final_categories_clean_3.xlsx` | `data/categories/final_categories_clean_3.xlsx` |
| `final_categories_clean_4.xlsx` | `data/categories/final_categories_clean_4.xlsx` |
| `places_canberra.parquet` | `data/overture/places_canberra.parquet` |
| `overture_tiles/` (whole folder) | `data/overture/overture_tiles/` |
| `overture_state_output/` (whole folder) | `data/overture/overture_state_output/` |
| `overture_taxonomy/` (whole folder) | `data/overture/overture_taxonomy/` |
| `analysis_output.txt` | `data/reports/analysis_output.txt` |
| `inspect_output.txt` | `data/reports/inspect_output.txt` |
| `kitchen_discovery_output.txt` | `data/reports/kitchen_discovery_output.txt` |
| `kitchen_overture_view.xlsx` | `data/reports/kitchen_overture_view.xlsx` |
| `pilot_enrich_output.csv` | `data/reports/pilot_enrich_output.csv` |
| `pilot_enrich_output_backup_before_retry.csv` | `data/reports/pilot_enrich_output_backup_before_retry.csv` |
| `new_overture_mental_health.csv` | `data/reports/new_overture_mental_health.csv` |
| `new_overture_mental_health.bak` | `data/reports/new_overture_mental_health.bak` |
| `business_urls_analysis_copy.xlsx` | `data/reports/business_urls_analysis_copy.xlsx` |
| `design_master_db.md` | `docs/design_master_db.md` |
| `design_supabase.md` | `docs/design_supabase.md` |
| `supabase_schema.sql` | `docs/supabase_schema.sql` |
| `models 1.py` | `reference/models 1.py` |
| `models 2.py` | `reference/models 2.py` |

**Not moved** (stay in `D:\scrping`): `maps_scraper_full.py`, `au_postcodes.csv`, `business_urls.xlsx` (and
`progress.txt` / `business_urls_live.csv` / `debug_*.txt` when the scraper creates them: it uses fixed `D:\scrping`
paths), `README.md`, `requirements.txt`, `.gitignore`, `.env.example`, `_archive/`.

## Files changed because of the move
- The six scripts in `scripts/`: only their path settings (paths now relative to the project folder).
- `.gitignore`: `!overture_taxonomy/*.csv` -> `!data/overture/overture_taxonomy/*.csv`.
- `README.md`: new folder overview and commands.

## How to move everything back
1. Move each file from the "New path" column back to the "Old path" column.
2. Copy the 6 scripts, `.gitignore` and `README.md` from `_archive/backups_2026-12-22/` back to `D:\scrping`
   (the old versions expect their files in the main folder).
