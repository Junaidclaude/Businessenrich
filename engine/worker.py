"""
worker.py - the engine worker on your PC. It polls the jobs table, claims the oldest queued job (two workers can
never get the same job: engine_claim_job uses a row lock), runs it, and writes progress, errors and a heartbeat.

    python engine/worker.py              # run until Ctrl+C
    python engine/worker.py --once       # run queued jobs until the queue is empty, then stop (for tests)
    options: --name local-worker

- Overture part: overture_area.run_country (existing overture_collector logic: tiles, resume-safe downloads).
- Google part: a STUB for now. Google locations are marked 'not_implemented' (phase C).
- Pause / Cancel (from the admin page) are checked between tiles, batches and steps. A paused job keeps its
  finished locations; Resume continues with the rest. Nothing is ever merged or deleted here.
- Engine key only from engine/.env (never printed; blanked in every error text).
- A log is written to engine/state/worker.log (git-ignored).
"""

import argparse
import os
import threading
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime, timezone

import common as C
import load_to_supabase as L
import overture_area as OA
import overture_collector as OC

VERSION = "engine-worker/0.1"
HEARTBEAT_SECONDS = 5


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
            if any(r["overture_status"] in ("pending", "running") for r in jl):
                self.overture(job, jl, totals)
            jl = self.job_locations(jid)
            g = [r for r in jl if r["google_status"] in ("pending", "running")]
            if g:
                self.check_stop(job)
                self.set_jl(jid, [(r["location_id"], {"google_status": "not_implemented"}) for r in g],
                            "google stub (phase C)")
                self.log(f"   Google: {len(g)} location(s) marked 'not_implemented' (phase C)")
            jl = self.job_locations(jid)
            done = sum(1 for r in jl if r["overture_status"] in ("done", "already_done", "skip")
                       and r["google_status"] in ("done", "already_done", "skip", "not_implemented"))
            failed = sum(1 for r in jl if "failed" in (r["overture_status"], r["google_status"]))
            body = {"status": "failed" if failed else "done", "locations_done": done, "locations_failed": failed,
                    "finished_at": now_iso(), "progress_text": "finished" + (" (Google: not implemented yet)" if g else ""),
                    "rows_loaded": totals["rows_loaded"]}
            if failed:
                body["error"] = f"{failed} location(s) failed - see the location rows"
            if totals["db_before"] is not None:
                body.update(db_size_mb_before=totals["db_before"], db_size_mb_after=totals["db_after"])
            OA.patch(self.db, "jobs", {"id": f"eq.{jid}", "status": "eq.running"}, body, "finish job")
            self.log(f"JOB {jid}: {body['status']} ({done} done, {failed} failed)")
        except Halt as h:
            jl = self.job_locations(jid)
            back = [(r["location_id"], {"overture_status": "pending"}) for r in jl if r["overture_status"] == "running"]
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

    # ------------------------------------------------------------------------------------------ loop
    def claim(self):
        rows = self.db.rpc("engine_claim_job", "claim a job", {"p_worker": self.name})
        return rows[0] if rows else None

    def mine_running(self):
        return self.db.call("GET", "/jobs", "my running jobs", params={
            "select": "*", "status": "eq.running", "claimed_by": f"eq.{self.name}", "order": "id"}).json()

    def loop(self, once=False):
        self.log(f"worker '{self.name}' started ({VERSION}); polling for jobs. Ctrl+C to stop.")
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
            if once:
                self.log("queue empty - stopping (--once)")
                return
            try:
                poll = OA.settings(self.db)["poll_seconds"]
            except OA.JobError:
                poll = 10
            time.sleep(poll)

    def close(self):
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
