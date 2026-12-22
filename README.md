# Business data project (Australia)

Collects and cleans Australian business data from two sources, for one master business database:

- **Google Maps** listings (`maps_scraper_full.py`, Selenium) – website, phone, category, address.
- **Overture Maps** open places data (`overture_collector.py`) – all categories, per state.

On top of that: one final category list (Google categories + Overture categories with stable IDs), a polite pilot
crawler for business websites, and the design of the future Supabase (Postgres) database.

> **The data is NOT in git.** Parquet, Excel, CSV, downloaded tiles, outputs and backups are excluded by
> `.gitignore`. After cloning you must put the input files back yourself (see "Inputs" below).
> **Secrets are not in git either.** Create `.env` from `.env.example` and fill it in locally.

## Folder overview

```
D:\scrping
├── maps_scraper_full.py, au_postcodes.csv, business_urls.xlsx   Google Maps scraper + its files (stay together here;
│                                                                  progress.txt / business_urls_live.csv appear here too)
├── scripts/          overture_collector, build_categories, analyze_places, pilot_enrich, kitchen_candidates, inspect_places
├── data/
│   ├── categories/   Google category list, category_ids, category_overrides, category_mapping_*, final_categories_clean_*
│   ├── overture/     places_canberra.parquet, overture_taxonomy/, overture_tiles/, overture_state_output/
│   └── reports/      analysis, inspect, kitchen and pilot outputs, new_overture_mental_health.csv, Excel analysis copy
├── docs/             design notes (Hinglish), supabase_schema.sql (design, untested), MOVES.md (old -> new paths)
├── reference/        models 1.py, models 2.py (old Django models, blueprint only)
├── _archive/         backups and old runs
└── README.md, requirements.txt, .gitignore, .env.example
```

Scripts in `scripts/` find their files relative to the project folder, so they work from wherever you start them.

## Setup

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      (then fill in .env; never commit it)
```

## Inputs you must provide (not in git)

`au_postcodes.csv` (main folder), and in `data/categories/`: `category_overrides.csv` (your manual decisions).
For the older analyses: `data/overture/places_canberra.parquet`, `business_urls.xlsx`,
`data/reports/new_overture_mental_health.csv`. (In git: `category_ids.csv`, `category_mapping_4.csv`, the Google
category list and the Overture taxonomy CSVs.)

## How to run (from D:\scrping)

| Script | Command |
|---|---|
| Overture, one state | `python scripts\overture_collector.py --state ACT --dry-run` (tiles + estimate only), then `python scripts\overture_collector.py --state ACT`; `--process-only` re-processes downloaded tiles; `--release 2026-12-16.0` pins a release |
| Categories | `python scripts\build_categories.py` (writes `data/categories/category_mapping_N.csv` and `final_categories_clean_N.xlsx`; never overwrites; IDs stay in `category_ids.csv`) |
| Quality analysis | `python scripts\analyze_places.py --xlsx data\reports\business_urls_analysis_copy.xlsx` (`--check` = quick checks only). Note: it rewrites `data/reports/analysis_output.txt` and `new_overture_mental_health.csv` |
| Inspect parquet | `python scripts\inspect_places.py [file.parquet]` |
| Kitchen analysis | `python scripts\kitchen_candidates.py --discover` or `--view` |
| Pilot crawler | `python scripts\pilot_enrich.py [--limit N] [--max-minutes M]`, `--summary`, `--retry-dns-errors` |
| Google Maps scraper | `python maps_scraper_full.py` (settings at the top of the file) |

`overture_collector.py` and `build_categories.py` never overwrite outputs (a new name with `_2`, `_3` … is used).
