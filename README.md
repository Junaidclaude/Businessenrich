# BusinessEnrich

A database of Australian (and NZ) businesses: collected from Overture Maps and Google Maps, cleaned and merged, with
categories, keywords, people, social links and checked emails. A Next.js website shows it (public company search,
admin pages); a Python engine on your PC does the collecting and checking. Data lives in Supabase (Postgres).

Current state, numbers and open points: **[docs/FINAL_STATUS.md](docs/FINAL_STATUS.md)**.

## Folders

| folder | what |
|---|---|
| `web/` | the website (Next.js 16, Supabase auth). Vercel deploys the `main` branch. Only the publishable key, in `web/.env.local` |
| `engine/` | Python engine: `worker.py` (runs the jobs from Admin > Jobs and starts the email checker), collectors, email check, `run_sql.py` |
| `engine/sql/` | SQL files, run one at a time with `run_sql.py` (dry run first) |
| `engine/deploy/` | optional: the email checker as a service on a Linux server |
| `loader/`, `scripts/`, `data/`, `reference/`, `maps_scraper_full.py` | the first-generation loader, Overture / category scripts and their inputs (kept; the worker replaced most of them) |
| `docs/` | design notes, the email rules (`email_check.md`, `EMAIL_VALIDATION_LOGIC.md`), `FINAL_STATUS.md` |

## Setup (Windows)

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy engine\.env.example engine\.env      (fill in SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_DB_URL; never commit it)
cd web && npm install && copy .env.local.example .env.local   (publishable key only; never the secret key)
```

Secrets stay in `engine/.env` (git-ignored). Always run the engine with the repo's Python: `.venv\Scripts\python.exe`.

## Run

| what | command |
|---|---|
| worker + email checker | `engine\start_worker.bat` (or `.venv\Scripts\python.exe engine\worker.py`); one worker per name |
| email checker only | `.venv\Scripts\python.exe engine\email_validate.py --serve` |
| email setup check (DNS, port 25, IP self test) | `.venv\Scripts\python.exe engine\email_validate.py --check` |
| email rule tests | `.venv\Scripts\python.exe engine\email_rules_test.py` and `engine\email_cases_test.py` |
| SQL file | `.venv\Scripts\python.exe engine\run_sql.py engine\sql\FILE.sql` (dry run), then `--apply` |
| website locally | `cd web && npm run dev` (http://127.0.0.1:3000); `npm run build` before pushing |

## Email check in one paragraph

Every collected email gets a **score** (how sure we are the mailbox exists) and a status: verified (the mail server
accepted the mailbox), unverified (domain and mail server fine, mailbox not tested), risky, unknown, invalid or do
not contact. A separate **business match** (high / medium / low) says whether the email fits the company. No email is
ever guessed or changed (typo fixes are only suggested); no answer, a block or a timeout is never invalid. The
mailbox test is our own SMTP check (no email is sent, no paid API); from the home PC it asks only Google's mail
servers because the home IP is on the Spamhaus PBL. Details: [docs/email_check.md](docs/email_check.md).
