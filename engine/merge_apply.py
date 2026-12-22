"""
merge_apply.py - Phase B/C: merge AUTO matches (Google row survives), and undo a merge.

    python engine/merge_apply.py --limit 10                 # PREVIEW: what would change (writes nothing)
    python engine/merge_apply.py --limit 10 --apply         # merge 10 auto matches
    python engine/merge_apply.py --google-ids 55501 --apply # merge only these Google rows (if they are auto)
    python engine/merge_apply.py --undo 3                   # undo business_merges row 3

Uses exactly the matching of merge_dryrun.compute() (same strict rules). REVIEW items are never merged here.

One merge (Google row G survives, Overture row O is merged away):
  1. CSV backup of G and O (full rows) + O's social profiles / people / keywords, BEFORE any write
     (data/backups/merge_backup_<time>.csv).
  2. business_merges row: method, score, distance, status 'auto', survivor_before, merged_before (for undo).
  3. O.merged_into_id = G (O keeps all its own values; nothing on O is changed or deleted).
  4. G: source 'both', overture_id = O's id; ONLY EMPTY fields of G are filled from O; other_phones / emails get
     O's extra values added; enrich_status '' (not yet enriched; it is no longer Google-only).
  5. field_sources on G (source 'overture'): every filled value (is_current = true) and every DIFFERENT value
     (is_current = false, note 'conflict'). The Google value stays; the conflict also goes to a conflict CSV.
  6. O's social profiles / people / keywords are moved to G (ids recorded in business_merges.moved for undo).
  7. location_stats.matched of G's location is recounted.
Undo: G gets back exactly the values it had before (only the fields the merge changed, and only if nobody changed
them since), O.merged_into_id = null, moved rows go back, the merge's field_sources rows get is_current = false
(kept, not deleted), business_merges.status = 'undone'.
"""

import argparse
import csv
import datetime as dt
import json
import os

import common as C
import overture_area as OA
import overture_collector as OC
import merge_dryrun as MD

FILL = ["phone", "phone_e164", "email", "website_url", "domain", "address", "suburb", "postcode",
        "overture_category", "final_category_id", "is_business_like"]
ADD_ARRAYS = ["other_phones", "emails"]
COMPARE = ["name", "phone_e164", "email", "website_url", "domain", "address", "state", "postcode"]
MOVE = {"social_profiles": ("platform", "handle"), "people": None, "business_keywords": ("keyword_id",)}
BACKUP_DIR = os.path.join(C.ROOT, "data", "backups")


def empty(v):
    return v is None or v == "" or v == [] or v == {}


def same(field, a, b):
    if field == "name":
        return MD.words(a) == MD.words(b)
    if field == "website_url":
        return OC.norm_domain(str(a)) == OC.norm_domain(str(b))
    return str(a).strip().lower() == str(b).strip().lower()


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def row(db, bid):
    r = db.call("GET", "/businesses", f"read business {bid}", params={"select": "*", "id": f"eq.{bid}"}).json()
    if not r:
        C.stop(f"business {bid} not found")
    r = r[0]
    r.pop("geog", None)
    return r


def plan(g, o):
    """What the merge would change on G. Returns (set_fields, field_source_rows, conflicts)."""
    upd, fs, conf = {}, [], []
    for f in FILL:
        if empty(g.get(f)) and not empty(o.get(f)):
            upd[f] = o[f]
            if f not in ("is_business_like", "final_category_id"):
                fs.append({"field": f, "value": str(o[f]), "is_current": True, "note": "filled from Overture by merge"})
    for f in ADD_ARRAYS:
        extra = [v for v in (o.get(f) or []) if v and v not in (g.get(f) or [])]
        if extra:
            upd[f] = list(g.get(f) or []) + extra
            for v in extra:
                fs.append({"field": f, "value": str(v), "is_current": True, "note": "added from Overture by merge"})
    for f in COMPARE:
        if f in upd:
            continue
        gv, ov = g.get(f), o.get(f)
        if not empty(gv) and not empty(ov) and not same(f, gv, ov):
            conf.append({"field": f, "google_value": gv, "overture_value": ov})
            fs.append({"field": f, "value": str(ov), "is_current": False, "note": "conflict: Google value kept"})
            fs.append({"field": f, "value": str(gv), "is_current": True, "note": "conflict: Google value kept",
                       "source": "google"})
    upd.update({"source": "both", "overture_id": o["overture_id"]})
    if g.get("enrich_status") in ("", "google_only", None):      # keep a real website-visit result (ok, ...)
        upd["enrich_status"] = ""
    return upd, fs, conf


def recount_matched(db, location_ids):
    for lid in {l for l in location_ids if l}:
        n = db.count("businesses", {"location_id": f"eq.{lid}", "source": "eq.both", "merged_into_id": "is.null"})
        db.upsert("location_stats", [{"location_id": lid, "matched": n}], "location_id", "location_stats matched")


def move_rows(db, table, keys, from_id, to_id, ids=None):
    """Move rows of `table` from business from_id to to_id; skips rows that would clash with a unique key."""
    sel = "id" + ("," + ",".join(keys) if keys else "")
    src = OA.get_all(db, f"/{table}", {"select": sel, "business_id": f"eq.{from_id}", "order": "id"}, f"read {table}")
    if ids is not None:
        src = [r for r in src if r["id"] in set(ids)]
    if keys:
        have = {tuple(r[k] for k in keys) for r in OA.get_all(
            db, f"/{table}", {"select": sel, "business_id": f"eq.{to_id}", "order": "id"}, f"read {table}")}
        src = [r for r in src if tuple(r[k] for k in keys) not in have]
    mv = [r["id"] for r in src]
    if mv:
        OA.patch(db, table, {"id": "in.(" + ",".join(map(str, mv)) + ")"}, {"business_id": to_id}, f"move {table}")
    return mv


def do_merge(db, p, g, o, upd=None, fs=None, conf=None, note_extra="", merge_id=None):
    """ONE merge (Google row g survives, Overture row o merged away). p needs method, score, distance_m, reason.
    merge_id: an existing REVIEW row that an admin accepted (it becomes 'accepted'); else a new 'auto' row.
    Returns (merge_id, moved, conflicts). The caller makes the backup first."""
    if upd is None:
        upd, fs, conf = plan(g, o)
    if merge_id:
        m = OA.patch(db, "business_merges", {"id": f"eq.{merge_id}", "status": "eq.review", "decision": "eq.accept"}, {
            "status": "accepted", "survivor_before": g, "merged_before": o,
            "note": f"{p['reason']} | accepted by an admin, merged by the engine"}, "accept review row")
        if not m:
            raise OA.JobError(f"merge #{merge_id} is no longer an accepted review item")
        m = m[0]
    else:
        m = db.call("POST", "/business_merges", "insert business_merges", body={
            "survivor_id": g["id"], "merged_id": o["id"], "method": p["method"], "score": p["score"],
            "distance_m": p["distance_m"] if p["distance_m"] != "" else None, "status": "auto",
            "survivor_before": g, "merged_before": o, "decided_at": now(),
            "note": f"auto merge (strict rules v2){note_extra}: {p['reason']}"}, prefer="return=representation").json()[0]
    OA.patch(db, "businesses", {"id": f"eq.{o['id']}"}, {"merged_into_id": g["id"]}, "mark Overture row merged")
    OA.patch(db, "businesses", {"id": f"eq.{g['id']}"}, upd, "update Google row")
    rows = [{"business_id": g["id"], "field": x["field"], "value": x["value"], "source": x.get("source", "overture"),
             "source_id": g["google_place_key"] if x.get("source") == "google" else o["overture_id"],
             "is_current": x["is_current"], "note": f"{x['note']} (merge #{m['id']})"} for x in fs]
    if rows:
        db.rpc("loader_upsert_field_sources", "field_sources", {"rows": rows})
    fs_ids = [r["id"] for r in OA.get_all(db, "/field_sources", {
        "select": "id,note", "business_id": f"eq.{g['id']}", "note": f"like.*(merge #{m['id']})", "order": "id"},
        "read merge field_sources")]
    moved = {"changed_fields": sorted(upd.keys()), "field_sources": fs_ids}
    for t, keys in MOVE.items():
        moved[t] = move_rows(db, t, keys, o["id"], g["id"])
    OA.patch(db, "business_merges", {"id": f"eq.{m['id']}"}, {"moved": moved}, "record moved ids")
    cf = [dict(c, merge_id=m["id"], google_id=g["id"], overture_business_id=o["id"], google_name=g["name"],
               overture_name=o["name"]) for c in conf]
    return m["id"], moved, cf


# ---------------------------------------------------------------------------------------------- review
def accept_reviews(db, log=C.say):
    """Merge the REVIEW items an admin ACCEPTED in the web app (business_merges.decision = 'accept').
    Same merge as an auto merge (do_merge), on the existing row. A JSON backup of both rows (+ the rows that move)
    is written BEFORE any change. A pair that can no longer be merged gets a note and goes back to the queue."""
    todo = OA.get_all(db, "/business_merges", {"select": "*", "status": "eq.review", "decision": "eq.accept",
                                               "order": "id"}, "accepted review items")
    done = 0
    for m in todo:
        g, o = row(db, m["survivor_id"]), row(db, m["merged_id"])
        why = ("the Google row is merged already" if g["merged_into_id"] else
               "the Overture row is merged already" if o["merged_into_id"] else
               "the Google row is not a Google-only row any more" if g["source"] != "google" else
               "the other row is not an Overture-only row" if o["source"] != "overture" else "")
        if why:
            OA.patch(db, "business_merges", {"id": f"eq.{m['id']}"},
                     {"decision": "", "decision_note": f"engine could not merge: {why}"}, "review back to queue")
            log(f"   review #{m['id']}: NOT merged ({why}); back in the queue with a note")
            continue
        os.makedirs(BACKUP_DIR, exist_ok=True)
        extra = {t: OA.get_all(db, f"/{t}", {"select": "*", "business_id": f"eq.{o['id']}", "order": "id"}, f"backup {t}")
                 for t in MOVE}
        bpath = os.path.join(BACKUP_DIR, f"review_accept_{m['id']}_{dt.datetime.now():%Y%m%d_%H%M%S}.json")
        with open(bpath, "x", encoding="utf-8") as fh:
            json.dump({"merge": m, "survivor": g, "merged": o, "merged_rows": extra}, fh, default=str, ensure_ascii=False)
        p = {"method": m["method"], "score": m["score"], "distance_m": m["distance_m"],
             "reason": (m.get("note") or "").replace("review (google_area run): ", "")}
        mid, moved, conf = do_merge(db, p, g, o, merge_id=m["id"])
        recount_matched(db, [g["location_id"]])
        for kid in {k["keyword_id"] for k in OA.get_all(db, "/business_keywords", {
                "select": "keyword_id", "business_id": f"eq.{g['id']}", "order": "id"}, "keywords of survivor")}:
            db.rpc("engine_refresh_keyword_stats", "keyword stats", {"p_keyword_id": kid})
        done += 1
        log(f"   review #{mid}: merged G#{g['id']} '{g['name']}' + O#{o['id']} ({len(conf)} conflict(s), "
            f"backup {os.path.relpath(bpath, C.ROOT)})")
    return done


# ---------------------------------------------------------------------------------------------- merge
def merge(db, args):
    C.say(f"MODE: {'APPLY (writes to Supabase)' if args.apply else 'PREVIEW (writes nothing)'}")
    proposals, _, _ = MD.compute(db)
    auto = [p for p in proposals if p["status"] == "auto"]
    if args.google_ids:
        want = {int(x) for x in args.google_ids.split(",")}
        pick = [p for p in auto if p["google_id"] in want]
        missing = want - {p["google_id"] for p in pick}
        if missing:
            C.say(f"not an AUTO match now (skipped): {sorted(missing)}")
    else:
        by_m = {m: [p for p in auto if p["method"] == m] for m in ("phone", "domain", "name_geo")}
        pick, i = [], 0
        while len(pick) < args.limit and any(i < len(v) for v in by_m.values()):
            for m in ("phone", "domain", "name_geo"):
                if i < len(by_m[m]) and len(pick) < args.limit:
                    pick.append(by_m[m][i])
            i += 1
    C.say(f"auto matches available {len(auto)}; chosen {len(pick)}")
    if not pick:
        return

    items = []
    for p in pick:
        g, o = row(db, p["google_id"]), row(db, p["overture_business_id"])
        if g["source"] != "google" or g["merged_into_id"] or o["source"] != "overture" or o["merged_into_id"]:
            C.stop(f"pair G{g['id']} / O{o['id']} is no longer google / overture (changed since the dry run)")
        upd, fs, conf = plan(g, o)
        items.append((p, g, o, upd, fs, conf))

    # show before / after
    for p, g, o, upd, fs, conf in items:
        C.say("-" * 100)
        C.say(f"{p['method']:8} G#{g['id']} '{g['name']}'  <-  O#{o['id']} '{o['name']}'  ({p['distance_m']} m, "
              f"score {p['score']})")
        for f, v in upd.items():
            C.say(f"      {f:18} before {json.dumps(g.get(f), ensure_ascii=False)[:50]:52} after "
                  f"{json.dumps(v, ensure_ascii=False)[:50]}")
        for c in conf:
            C.say(f"      CONFLICT {c['field']:9} Google kept {str(c['google_value'])[:40]!r}  Overture "
                  f"{str(c['overture_value'])[:40]!r} -> field_sources")
    if not args.apply:
        C.say("\nPREVIEW finished: nothing written.")
        return

    size0 = C.db_size_mb(db)
    if size0 + 1 > C.SIZE_LIMIT_MB:
        C.stop(f"database {size0} MB: too close to the {C.SIZE_LIMIT_MB} MB limit")

    # 1. backup BEFORE any write
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    bpath = C.free_name(os.path.join(BACKUP_DIR, f"merge_backup_{stamp}.csv"))
    with open(bpath, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["role", "table", "id", "business_id", "row_json"])
        for p, g, o, *_ in items:
            w.writerow(["survivor", "businesses", g["id"], g["id"], json.dumps(g, ensure_ascii=False, default=str)])
            w.writerow(["merged", "businesses", o["id"], o["id"], json.dumps(o, ensure_ascii=False, default=str)])
            for t in MOVE:
                for r in OA.get_all(db, f"/{t}", {"select": "*", "business_id": f"eq.{o['id']}", "order": "id"}, t):
                    w.writerow(["merged_child", t, r["id"], o["id"], json.dumps(r, ensure_ascii=False, default=str)])
    C.say(f"\nbackup written: {os.path.relpath(bpath, C.ROOT)}")

    conflicts, done = [], []
    for p, g, o, upd, fs, conf in items:
        mid, moved, cf = do_merge(db, p, g, o, upd, fs, conf)
        conflicts += cf
        done.append((mid, g, o))
        C.say(f"merged #{mid}: G#{g['id']} <- O#{o['id']}  (fields set {len(upd)}, field_sources {len(moved['field_sources'])}, "
              f"moved socials {len(moved['social_profiles'])}, people {len(moved['people'])}, "
              f"keywords {len(moved['business_keywords'])})")
    recount_matched(db, [g["location_id"] for _, g, _ in done])

    if conflicts:
        cpath = C.free_name(os.path.join(C.REPORTS, "merge_conflicts.csv"))
        with open(cpath, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(conflicts[0].keys()))
            w.writeheader()
            w.writerows(conflicts)
        C.say(f"conflict list: {os.path.relpath(cpath, C.ROOT)} ({len(conflicts)})")
    C.say(f"database size: before {size0} MB -> after {C.db_size_mb(db)} MB (limit {C.SIZE_LIMIT_MB} MB)")
    show_merges(db, [d[0] for d in done])


def show_merges(db, ids):
    rows = OA.get_all(db, "/business_merges", {
        "select": "id,survivor_id,merged_id,method,score,distance_m,status,moved,undone_at,created_at",
        "id": "in.(" + ",".join(map(str, ids)) + ")", "order": "id"}, "read business_merges")
    C.say("\nbusiness_merges rows:")
    for r in rows:
        mv = r["moved"] or {}
        C.say(f"   #{r['id']:<4} survivor {r['survivor_id']:<6} merged {r['merged_id']:<6} {r['method']:8} "
              f"score {r['score']}  {r['distance_m']} m  status {r['status']:7} fields {len(mv.get('changed_fields', []))}"
              f"  field_sources {len(mv.get('field_sources', []))}  undone_at {r['undone_at'] or '-'}")


# ---------------------------------------------------------------------------------------------- undo
def undo(db, mid):
    ms = db.call("GET", "/business_merges", "read merge", params={"select": "*", "id": f"eq.{mid}"}).json()
    if not ms:
        C.stop(f"business_merges #{mid} not found")
    m = ms[0]
    if m["status"] not in ("auto", "accepted"):
        C.stop(f"business_merges #{mid} has status '{m['status']}' (only an active merge can be undone)")
    mv, before = m["moved"] or {}, m["survivor_before"]
    g, o = row(db, m["survivor_id"]), row(db, m["merged_id"])
    if o["merged_into_id"] != g["id"]:
        C.stop(f"O#{o['id']} is not merged into G#{g['id']} any more")
    # the fields the merge set must still have the merge's values (nobody changed them since)
    expect, _, _ = plan(before, m["merged_before"])
    changed_since = [f for f in mv.get("changed_fields", []) if json.dumps(g.get(f), default=str) != json.dumps(expect.get(f), default=str)]
    if changed_since:
        C.stop(f"G#{g['id']}: fields changed after the merge, undo refused: {changed_since}")
    restore = {f: before.get(f) for f in mv.get("changed_fields", [])}
    C.say(f"UNDO merge #{mid}: G#{g['id']} '{g['name']}' / O#{o['id']} '{o['name']}'")
    for f, v in restore.items():
        C.say(f"      {f:18} now {json.dumps(g.get(f), ensure_ascii=False)[:50]:52} back to "
              f"{json.dumps(v, ensure_ascii=False)[:50]}")
    OA.patch(db, "businesses", {"id": f"eq.{g['id']}"}, restore, "restore Google row")   # frees overture_id first
    OA.patch(db, "businesses", {"id": f"eq.{o['id']}"}, {"merged_into_id": None}, "un-merge Overture row")
    for t, keys in MOVE.items():
        if mv.get(t):
            move_rows(db, t, keys, g["id"], o["id"], ids=mv[t])
    if mv.get("field_sources"):
        OA.patch(db, "field_sources", {"id": "in.(" + ",".join(map(str, mv["field_sources"])) + ")"},
                 {"is_current": False, "note": f"merge #{mid} undone"}, "field_sources not current")
    OA.patch(db, "business_merges", {"id": f"eq.{mid}"}, {"status": "undone", "undone_at": now()}, "mark undone")
    recount_matched(db, [g["location_id"]])
    g2, o2 = row(db, g["id"]), row(db, o["id"])
    C.say(f"after undo: G source {g2['source']}, overture_id {g2['overture_id']}; O merged_into_id {o2['merged_into_id']}")
    show_merges(db, [mid])


def main():
    ap = argparse.ArgumentParser(description="merge AUTO matches / undo a merge")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--google-ids", default="")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", type=int)
    a = ap.parse_args()
    C.utf8_console()
    db = C.connect()
    if a.undo:
        undo(db, a.undo)
    else:
        merge(db, a)


if __name__ == "__main__":
    main()
