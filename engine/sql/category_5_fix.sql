-- category_5_fix.sql : admin choice fixed (asked by the user, 2026-12-23)
-- "Mental health service" was mapped to G0606 Metal heat treating service by mistake (a bad "similar name"
-- suggestion). It now means O0536 Behavioral or Mental Health Clinic, like "Psychologist".
-- Safe to run twice. Updates the admin row and re-applies: only rows whose category came from this mapping change;
-- a category Overture gave is never changed.
select public.set_google_category_map('Mental health service', 'O0536') as result;
