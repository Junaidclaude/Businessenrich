"""
worker.py - the engine worker on your PC. It polls the jobs table, claims the oldest queued job (two workers can
never get the same job: engine_claim_job uses a row lock), runs it, and writes progress, errors and a heartbeat.

    python engine/worker.py              # run until Ctrl+C
    python engine/worker.py --once       # run queued jobs until the queue is empty, then stop (for tests)
    options: --name local-worker

- Overture part: overture_area.run_country (existing overture_collector logic: tiles, resume-safe downloads).
- Google part (PLAN_V2 K2): per location x the job's keyword, google_area.py --apply runs in its own process
  (own Chrome, polite website visits, strict merge rules). Locations already done / covered for the keyword are
  skipped (also when an earlier search of the SAME job covered them). A Google block page stops the whole job.
  Pause / Cancel are checked between locations (a running location finishes first).
- Pause / Cancel (from the admin page) are checked between tiles, batches and steps. A paused job keeps its
  finished locations; Resume continues with the rest. Nothing is ever merged or deleted here.
- The EMAIL CHECKER (email_validate.py --serve) starts with the worker in its own process: what Admin > Email check
  asks for (a typed email, a list, chosen companies) runs within seconds, even while a Google job runs. It also checks
  new emails every 5 minutes. Log: engine/state/email_checker.log. It stops when the worker stops.
- Engine key only from engine/.env (never printed; blanked in every error text).
- A log is written to engine/state/worker.log (git-ignored).
"""

import argparse
import ast
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime, timezone

import common as C
import load_to_supabase as L
import overture_area as OA
import overture_collector as OC
import merge_apply as MA

VERSION = "engine-worker/0.1"
HEARTBEAT_SECONDS = 20         # the website calls the engine online while the last beat is under 60 s old
REVIEWS_EVERY = 60             # accepted review items are looked for at most once a minute
SETTINGS_EVERY = 300           # engine_settings (poll_seconds) is read again every 5 minutes
MAILBOX_EVERY = 900            # the outreach mailbox (bounces / replies for Find email) is read every 15 minutes


def _raise(msg):              # loader errors must end the job, not the whole worker
    raise OA.JobError(C.redact(msg))


L.stop = _raise


class Halt(Exception):
    """the job was paused or cancelled in the browser"""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Worker:
    def __init__(self, name):
        self.name = name
        self.db = C.connect()                  # stops with a clear message if engine/.env is missing
        self.state, self.job_id, self.message = "idle", None, "started"
        self._alive = True
        self._email_warned = False             # "email check tables missing" is logged once
        self.email_proc, self._email_started = None, 0.0
        self._reviews_at, self._poll, self._poll_at = 0.0, 10, 0.0   # fewer requests while idle
        self._mailbox_at = 0.0
        os.makedirs(C.STATE_DIR, exist_ok=True)
        self.logf = open(os.path.join(C.STATE_DIR, "worker.log"), "a", encoding="utf-8")
        self.beat()
        threading.Thread(target=self._beat_loop, daemon=True).start()

    # ------------------------------------------------------------------------------------------ logging
    def log(self, text):
        line = f"{datetime.now():%H:%M:%S} {C.redact(text)}"
        C.say(line)
        self.logf.write(line + "\n")
        self.logf.flush()

    # ------------------------------------------------------------------------------------------ heartbeat
    def beat(self):
        self.db.upsert("engine_heartbeat", [{
            "worker_name": self.name, "last_seen": now_iso(), "state": self.state, "current_job_id": self.job_id,
            "message": self.message[:300], "app_version": VERSION}], "worker_name", "heartbeat")

    def _beat_loop(self):
        while self._alive:
            time.sleep(HEARTBEAT_SECONDS)
            try:
                self.beat()
            except BaseException as e:  # noqa: BLE001  (network trouble must not kill the worker)
                C.say(f"(heartbeat failed: {C.redact(e)[:150]})")

    def set_progress(self, job, text):
        self.message = text
        OA.patch(self.db, "jobs", {"id": f"eq.{job['id']}"}, {"progress_text": text[:300], "heartbeat_at": now_iso()},
                 "job progress")
        self.log("   " + text)

    def check_stop(self, job):
        rows = self.db.call("GET", "/jobs", "job status", params={"select": "status", "id": f"eq.{job['id']}"}).json()
        status = rows[0]["status"] if rows else "cancelled"
        if status in ("paused", "cancelled"):
            raise Halt(status)

    # ------------------------------------------------------------------------------------------ job
    def job_locations(self, job_id):
        return OA.get_all(self.db, "/job_locations", {
            "select": "location_id,overture_status,google_status,"
                      "locations(id,country,state,city,postcode,latitude,longitude,coord_flag)",
            "job_id": f"eq.{job_id}", "order": "location_id"}, "read job locations")

    def set_jl(self, job_id, rows, what):
        """rows: [(location_id, {fields})] -> one upsert per distinct field set."""
        groups = defaultdict(list)
        for lid, f in rows:
            groups[tuple(sorted(f))].append(dict(f, job_id=job_id, location_id=lid))
        for part in groups.values():
            OA.upsert_batches(self.db, "job_locations", part, "job_id,location_id", what)

    def run(self, job):
        jid = job["id"]
        self.state, self.job_id = "working", jid
        self.message = f"job {jid} ({job['type']})"
        self.log(f"JOB {jid}: type {job['type']}, keyword '{job.get('keyword_text') or job.get('keyword_id') or ''}'")
        try:
            jl = self.job_locations(jid)
            self.log(f"   {len(jl)} location(s)")
            totals = {"rows_loaded": 0, "db_before": None, "db_after": None}
            ran = False
            if any(r["overture_status"] in ("pending", "running") for r in jl):
                self.overture(job, jl, totals)
                self.link_locations()
                self.categories()
                ran = True
            jl = self.job_locations(jid)
            if any(r["google_status"] in ("pending", "running") for r in jl):
                self.google(job, jl, totals)
                self.categories()
                ran = True
            if ran and not self.email_checker_alive():
                self.email_check()           # new / changed emails get their score (the email checker does it itself)
            jl = self.job_locations(jid)
            done = sum(1 for r in jl if r["overture_status"] in ("done", "already_done", "skip")
                       and r["google_status"] in ("done", "already_done", "skip"))
            failed = sum(1 for r in jl if "failed" in (r["overture_status"], r["google_status"]))
            body = {"status": "failed" if failed else "done", "locations_done": done, "locations_failed": failed,
                    "finished_at": now_iso(), "progress_text": "finished", "rows_loaded": totals["rows_loaded"]}
            if failed:
                body["error"] = f"{failed} location(s) failed - see the location rows"
            if totals["db_before"] is not None:
                body.update(db_size_mb_before=totals["db_before"], db_size_mb_after=totals["db_after"])
            OA.patch(self.db, "jobs", {"id": f"eq.{jid}", "status": "eq.running"}, body, "finish job")
            self.log(f"JOB {jid}: {body['status']} ({done} done, {failed} failed)")
        except Halt as h:
            jl = self.job_locations(jid)
            back = [(r["location_id"], {"overture_status": "pending"}) for r in jl if r["overture_status"] == "running"]
            back += [(r["location_id"], {"google_status": "pending"}) for r in jl if r["google_status"] == "running"]
            if str(h) == "paused" and back:
                self.set_jl(jid, back, "pause: back to pending")
            self.log(f"JOB {jid}: {h} in the browser - stopped here" + (" (resume continues)" if str(h) == "paused" else ""))
        except BaseException as e:  # noqa: BLE001
            if isinstance(e, KeyboardInterrupt):
                raise
            msg = C.redact(str(e) if isinstance(e, OA.JobError) else f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
            self.log(f"JOB {jid}: FAILED\n{msg}")
            try:
                jl = self.job_locations(jid)
                bad = [(r["location_id"], {"overture_status": "failed", "error": msg[:500]})
                       for r in jl if r["overture_status"] in ("running", "pending")]
                bad += [(r["location_id"], {"google_status": "failed", "error": msg[:500]})
                        for r in jl if r["google_status"] in ("running", "pending")]
                if bad:
                    self.set_jl(jid, bad, "mark failed")
                OA.patch(self.db, "jobs", {"id": f"eq.{jid}"},
                         {"status": "failed", "error": msg[:4000], "finished_at": now_iso()}, "fail job")
            except BaseException as e2:  # noqa: BLE001
                self.log(f"   (could not write the error to the job: {C.redact(e2)[:200]})")
        finally:
            self.state, self.job_id, self.message = "idle", None, "waiting for jobs"

    def overture(self, job, jl, totals):
        jid = job["id"]
        st = OA.settings(self.db)
        todo = [r for r in jl if r["overture_status"] in ("pending", "running")]
        ids = [r["location_id"] for r in todo]
        have = {}
        for i in range(0, len(ids), 150):
            for s in self.db.call("GET", "/location_stats", "read location_stats", params={
                    "select": "location_id,overture_release,overture_rows",
                    "location_id": "in.(" + ",".join(map(str, ids[i:i + 150])) + ")"}).json():
                if s["overture_release"]:
                    have[s["location_id"]] = s
        already = [r for r in todo if r["location_id"] in have]
        if already:
            self.set_jl(jid, [(r["location_id"], {"overture_status": "already_done",
                                                  "overture_rows": have[r["location_id"]]["overture_rows"]})
                              for r in already], "already done")
            self.log(f"   Overture: {len(already)} location(s) already done (release "
                     f"{', '.join(sorted({have[r['location_id']]['overture_release'] for r in already}))})")
        rest = [r for r in todo if r["location_id"] not in have]
        if not rest:
            return
        self.set_progress(job, "asking Overture for the latest release")
        release = OC.latest_release()
        self.log(f"   Overture release: {release}")
        by_country = defaultdict(list)
        for r in rest:
            by_country[r["locations"]["country"]].append(r)
        for country, rs in by_country.items():
            self.check_stop(job)
            self.set_jl(jid, [(r["location_id"], {"overture_status": "running"}) for r in rs], "running")
            res = OA.run_country(self.db, job, country, [r["locations"] for r in rs], release, st,
                                 self.log, lambda: self.check_stop(job), lambda t: self.set_progress(job, t))
            if totals["db_before"] is None:
                totals["db_before"] = res["db_before"]
            totals["db_after"] = res["db_after"]
            if res["refused"]:
                raise OA.JobError(res["refused"])
            totals["rows_loaded"] += res["rows_sent"]
            done_ids = set(res["done_location_ids"])
            upd = []
            for r in rs:
                lid = r["location_id"]
                if lid in done_ids:
                    upd.append((lid, {"overture_status": "done", "overture_rows": res["counts"].get(lid, 0), "error": ""}))
                else:
                    upd.append((lid, {"overture_status": "failed", "overture_rows": 0,
                                      "error": "point is outside the downloaded tiles (flagged coordinate?)"}))
            self.set_jl(jid, upd, "overture result")
            fin = self.job_locations(jid)
            OA.patch(self.db, "jobs", {"id": f"eq.{jid}"}, {
                "locations_done": sum(1 for x in fin if x["overture_status"] in ("done", "already_done")),
                "locations_failed": sum(1 for x in fin if x["overture_status"] == "failed"),
                "rows_loaded": totals["rows_loaded"], "db_size_mb_before": totals["db_before"],
                "db_size_mb_after": totals["db_after"]}, "job counters")

    def reviews(self):
        """Review items an admin ACCEPTED in the web app are merged here (the web app has no secret key)."""
        try:
            n = MA.accept_reviews(self.db, self.log)
            if n:
                self.log(f"review queue: {n} accepted item(s) merged")
        except Exception as e:  # noqa: BLE001  (a review problem must not stop the job loop)
            self.log(f"review queue FAILED (nothing else affected): {C.redact(str(e))[:400]}")

    def link_locations(self):
        """new Overture rows get businesses.location_id (link_locations.py; only empty values are filled)."""
        try:
            p = subprocess.run([sys.executable, "-u", os.path.join(C.ENGINE, "link_locations.py"), "--apply"],
                               cwd=C.ENGINE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=1800, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            last = (p.stdout.strip().splitlines() or [""])[-1]
            self.log(f"   link locations: {last}" if p.returncode == 0 else
                     f"   link locations FAILED (job continues): {C.redact((p.stdout + p.stderr)[-400:])}")
        except Exception as e:  # noqa: BLE001  (a missing link only hides counts; the load itself is fine)
            self.log(f"   link locations FAILED (job continues): {C.redact(str(e))}")

    def categories(self):
        """new / changed businesses get YOUR subcategory (category_switch.py --auto: only those rows are written)."""
        try:
            p = subprocess.run([sys.executable, "-u", os.path.join(C.ENGINE, "category_switch.py"), "--auto"],
                               cwd=C.ENGINE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=1800, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            last = (p.stdout.strip().splitlines() or [""])[-1]
            self.log(f"   {last}" if p.returncode == 0 else
                     f"   category switch FAILED (job continues): {C.redact((p.stdout + p.stderr)[-400:])}")
        except Exception as e:  # noqa: BLE001  (a missing category only hides the row from category filters)
            self.log(f"   category switch FAILED (job continues): {C.redact(str(e))}")

    def email_check(self, run_id=None):
        """email check (email_validate.py): --auto = only new / changed emails, after a job; --run = a check that an
        admin requested on the website. Its own progress row shows on Admin > Email check."""
        args = ["--run", str(run_id)] if run_id else ["--auto"]
        try:
            p = subprocess.run([sys.executable, "-u", os.path.join(C.ENGINE, "email_validate.py"), *args],
                               cwd=C.ENGINE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=4 * 3600, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            last = (p.stdout.strip().splitlines() or [""])[-1]
            self.log(f"   {last}" if p.returncode == 0 else
                     f"   email check FAILED (nothing else affected): {C.redact((p.stdout + p.stderr)[-400:])}")
        except Exception as e:  # noqa: BLE001  (an email check problem must not stop jobs)
            self.log(f"   email check FAILED (nothing else affected): {C.redact(str(e))}")

    def start_email_checker(self):
        """email_validate.py --serve in its own process (at most one try every 5 minutes)"""
        if time.time() - self._email_started < 300:
            return
        self._email_started = time.time()
        try:
            logf = open(os.path.join(C.STATE_DIR, "email_checker.log"), "a", encoding="utf-8")
            self.email_proc = subprocess.Popen([sys.executable, "-u", os.path.join(C.ENGINE, "email_validate.py"), "--serve"],
                                               cwd=C.ENGINE, stdout=logf, stderr=subprocess.STDOUT,
                                               env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            self.log(f"email checker started (process {self.email_proc.pid}; log engine/state/email_checker.log)")
        except Exception as e:  # noqa: BLE001  (without it the worker still runs email checks itself)
            self.email_proc = None
            self.log(f"email checker could not start (the worker runs email checks itself): {C.redact(str(e))[:200]}")

    def mailbox(self):
        """email_mailbox.py: bounces and replies in the outreach mailbox mark Find email guesses. Logged only when it
        did something or failed (it says "off" every time while EMAIL_MAILBOX_USER is not set)."""
        try:
            p = subprocess.run([sys.executable, "-u", os.path.join(C.ENGINE, "email_mailbox.py")],
                               cwd=C.ENGINE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=600, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            last = (p.stdout.strip().splitlines() or [""])[-1]
            if p.returncode != 0:
                self.log(f"mailbox FAILED (nothing else affected): {C.redact((p.stdout + p.stderr)[-400:])}")
            elif "marked 0 bounced, 0 worked" not in last and "off" not in last and "no recent find" not in last:
                self.log(f"{last}")
        except Exception as e:  # noqa: BLE001  (a mailbox problem must not stop jobs)
            self.log(f"mailbox FAILED (nothing else affected): {C.redact(str(e))[:300]}")

    def email_checker_alive(self):
        return self.email_proc is not None and self.email_proc.poll() is None

    def stop_email_checker(self):
        if self.email_checker_alive():
            self.email_proc.terminate()
            try:
                self.email_proc.wait(timeout=15)
            except Exception:  # noqa: BLE001
                self.email_proc.kill()
            self.log("email checker stopped")

    def email_requests(self):
        """a check requested on the website (Admin > Email check) runs here; the website never runs it itself."""
        try:
            rows = self.db.call("GET", "/email_check_runs", "queued email check",
                                params={"select": "id", "status": "eq.queued", "order": "id", "limit": "1"}).json()
        except Exception as e:  # noqa: BLE001  (tables not created yet, or network trouble: try again next time)
            if not self._email_warned:
                self.log(f"email check queue not readable (engine/sql/email_check_1.sql not run yet?): {C.redact(str(e))[:200]}")
                self._email_warned = True
            return
        if rows:
            rid = rows[0]["id"]
            self.state, self.message = "working", f"email check #{rid}"
            self.log(f"EMAIL CHECK #{rid} (requested on the website)")
            try:
                self.email_check(rid)
            finally:
                self.state, self.message = "idle", "waiting for jobs"

    # ------------------------------------------------------------------------------------------ Google
    def google(self, job, jl, totals):
        jid = job["id"]
        kw_id, kw = job.get("keyword_id"), (job.get("keyword_text") or "").strip()
        if kw_id and not kw:
            rows = self.db.call("GET", "/keywords", "keyword", params={"select": "text", "id": f"eq.{kw_id}"}).json()
            kw = rows[0]["text"] if rows else ""
        if not kw or not kw_id:
            raise OA.JobError("this Google job has no keyword")
        todo = [r for r in jl if r["google_status"] in ("pending", "running")]
        s = OA.settings(self.db)   # admin Settings page: radius / zoom / cover radius (safe defaults if missing)
        gs = {"google_radius_km": float(s.get("google_radius_km") or 5), "google_zoom": int(s.get("google_zoom") or 13),
              "cover_km": float(s.get("cover_km") if s.get("cover_km") is not None else 5)}
        self.log(f"   Google '{kw}': {len(todo)} location(s) to search (radius {gs['google_radius_km']:g} km, "
                 f"zoom {gs['google_zoom']}, cover {gs['cover_km']:g} km)")
        for n, r in enumerate(todo, start=1):
            self.check_stop(job)
            lid, loc = r["location_id"], r["locations"] or {}
            st = self.db.call("GET", "/location_keyword_status", "keyword status", params={
                "select": "google_status,kw_google_rows", "location_id": f"eq.{lid}", "keyword_id": f"eq.{kw_id}"}).json()
            if st and st[0]["google_status"] in ("done", "covered"):
                self.set_jl(jid, [(lid, {"google_status": "already_done", "google_rows": st[0]["kw_google_rows"]})],
                            "google already done")
                self.log(f"   Google {n}/{len(todo)}: {loc.get('city')} {loc.get('postcode')} already {st[0]['google_status']} - skipped")
                continue
            self.set_jl(jid, [(lid, {"google_status": "running"})], "google running")
            self.set_progress(job, f"Google {n}/{len(todo)}: '{kw}' in {loc.get('city')} {loc.get('state')} {loc.get('postcode')}")
            logp = os.path.join(C.STATE_DIR, f"google_job_{jid}_loc_{lid}.log")
            cmd = [sys.executable, "-u", os.path.join(C.ENGINE, "google_area.py"), "--locations", str(lid),
                   "--keyword", kw, "--apply", "--rescrape",
                   "--radius-km", str(gs["google_radius_km"]), "--zoom", str(gs["google_zoom"]),
                   "--cover-km", str(gs["cover_km"])]
            t0 = time.time()
            with open(logp, "w", encoding="utf-8") as fh:
                proc = subprocess.run(cmd, cwd=C.ENGINE, stdout=fh, stderr=subprocess.STDOUT, timeout=3 * 3600,
                                      env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            with open(logp, encoding="utf-8", errors="replace") as fh:
                out = fh.read()
            mins = (time.time() - t0) / 60
            if proc.returncode != 0:
                tail = C.redact("\n".join(out.strip().splitlines()[-6:]))[:500]
                self.set_jl(jid, [(lid, {"google_status": "failed", "error": tail})], "google failed")
                self.db.upsert("tasks", [{"keyword_id": kw_id, "location_id": lid, "status": "failed",
                                          "error_kind": "blocked" if "Google is blocking" in out else "error",
                                          "last_error": tail}], "keyword_id,location_id", "task failed")
                self.log(f"   Google {n}/{len(todo)}: FAILED after {mins:.0f} min (log {os.path.relpath(logp, C.ROOT)})")
                if "Google is blocking" in out:
                    raise OA.JobError("Google shows a block / captcha page: the job stopped (nothing worked around). Try again later.")
                continue
            m = re.search(r"written: (\{.*\})", out)
            written = ast.literal_eval(m.group(1)) if m else {}   # the dict google_area prints
            new_rows = sum(written.get(k, 0) for k in ("new", "enrich", "review"))
            found = new_rows + written.get("update", 0) + written.get("unchanged", 0)
            totals["rows_loaded"] += new_rows
            self.set_jl(jid, [(lid, {"google_status": "done", "google_rows": found, "error": ""})], "google done")
            self.log(f"   Google {n}/{len(todo)}: done in {mins:.0f} min: {written}")
            fin = self.job_locations(jid)
            OA.patch(self.db, "jobs", {"id": f"eq.{jid}"}, {
                "locations_done": sum(1 for x in fin if x["overture_status"] in ("done", "already_done", "skip")
                                      and x["google_status"] in ("done", "already_done", "skip")),
                "locations_failed": sum(1 for x in fin if "failed" in (x["overture_status"], x["google_status"])),
                "rows_loaded": totals["rows_loaded"]}, "job counters")

    # ------------------------------------------------------------------------------------------ loop
    def claim(self):
        rows = self.db.rpc("engine_claim_job", "claim a job", {"p_worker": self.name})
        return rows[0] if rows else None

    def mine_running(self):
        return self.db.call("GET", "/jobs", "my running jobs", params={
            "select": "*", "status": "eq.running", "claimed_by": f"eq.{self.name}", "order": "id"}).json()

    def loop(self, once=False):
        self.log(f"worker '{self.name}' started ({VERSION}); polling for jobs. Ctrl+C to stop.")
        if not once:
            self.start_email_checker()
        for job in self.mine_running():
            self.log(f"resuming job {job['id']} (was running when this worker stopped)")
            self.run(job)
        while True:
            try:
                job = self.claim()
            except OA.JobError as e:
                self.log(f"could not claim a job: {e}")
                job = None
            if job:
                self.run(job)
                continue
            if time.monotonic() - self._reviews_at >= REVIEWS_EVERY:
                self._reviews_at = time.monotonic()
                self.reviews()
            if not self.email_checker_alive():
                self.start_email_checker()          # (again, if it stopped)
            if not self.email_checker_alive():
                self.email_requests()               # fallback: run a website check here
            if time.monotonic() - self._mailbox_at >= MAILBOX_EVERY:
                self._mailbox_at = time.monotonic()
                self.mailbox()
            if once:
                self.log("queue empty - stopping (--once)")
                return
            if time.monotonic() - self._poll_at >= SETTINGS_EVERY:
                self._poll_at = time.monotonic()
                try:
                    self._poll = OA.settings(self.db)["poll_seconds"]
                except OA.JobError:
                    self._poll = 10
            time.sleep(self._poll)

    def close(self):
        self.stop_email_checker()
        self._alive = False
        self.state, self.job_id, self.message = "stopped", None, "worker stopped"
        try:
            self.beat()
        except BaseException:  # noqa: BLE001
            pass


def main():
    ap = argparse.ArgumentParser(description="engine worker")
    ap.add_argument("--name", default="local-worker")
    ap.add_argument("--once", action="store_true", help="stop when the queue is empty")
    a = ap.parse_args()
    C.utf8_console()
    w = Worker(a.name)
    try:
        w.loop(once=a.once)
    except KeyboardInterrupt:
        w.log("Ctrl+C - stopping")
    finally:
        w.close()


if __name__ == "__main__":
    main()
