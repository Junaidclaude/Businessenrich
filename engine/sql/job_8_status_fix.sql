-- job_8_status_fix.sql (2026-12-25): job #8 (NZ Google test, Nelson East 7010) shows 'failed' by mistake.
-- A second worker started with the system Python (no duckdb) took over the running job (same worker name
-- 'local-worker'), failed at once and wrote 'failed'. The first worker finished the location: job_locations
-- 883 = done (33 rows), task done. Its own "finish job" only updates a job that is still 'running'.
-- Only this one row changes, and only while location 883 is done. Safe to run twice.
-- Backup: engine/state/backup/job_8_before_status_fix.csv

update public.jobs
   set status = 'done', locations_done = 1, locations_failed = 0, error = '', progress_text = 'finished',
       finished_at = now()
 where id = 8
   and status = 'failed'
   and exists (select 1 from public.job_locations jl
                where jl.job_id = 8 and jl.location_id = 883 and jl.google_status = 'done');
