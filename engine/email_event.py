"""
SAVE BOUNCES AND DO-NOT-CONTACT ADDRESSES (table email_events, add-only: a row is never changed or removed).

    python email_event.py add EMAIL EVENT [--note TEXT]          DRY RUN: shows what would be added
    python email_event.py add EMAIL EVENT [--note TEXT] --apply  adds it
    python email_event.py import FILE.csv [--apply]              many at once: columns email,event[,note][,event_at]
    python email_event.py list [--event EVENT]                   what is saved

EVENT: hard_bounce (mailbox does not exist) | do_not_contact (never email it) | unsubscribed | complaint |
       soft_bounce | sent | bounce_cleared (cancels the hard_bounce before it: a test click, or it worked after all)
What happens (email_rules.py): hard_bounce -> invalid (until a later bounce_cleared); do_not_contact / unsubscribed /
complaint -> suppressed.
All of these get email_checks.do_not_contact = true, and the companies export leaves them out. It counts for the
address on EVERY business. The next email check (worker, or python email_validate.py --apply) applies it.
"""
import argparse
import csv
import datetime as dt
import sys

import common as C
import run_sql

EVENTS = ("hard_bounce", "do_not_contact", "unsubscribed", "complaint", "soft_bounce", "sent", "bounce_cleared")
BOUNCE_PAIR = ("hard_bounce", "bounce_cleared")      # these two cancel each other: the latest of them counts


def clean(email):
    e = (email or "").strip().strip("<>").lower()
    if e.startswith("mailto:"):
        e = e[7:]
    return e if "@" in e and "." in e.split("@")[-1] and " " not in e else ""


def parse_when(s):
    if not s:
        return dt.datetime.now(dt.timezone.utc)
    t = dt.datetime.fromisoformat(s.strip())
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def add(db, rows, apply):
    """rows: [(email, event, note, when)] -> how many added (events already saved for that address are skipped)"""
    have, last = set(), {}
    for e, ev in db.execute("select email, event from public.email_events order by event_at, id").fetchall():
        have.add((e, ev))
        if ev in BOUNCE_PAIR:
            last[e] = ev
    new = []
    for r in rows:
        e, ev = r[0], r[1]
        if ev in BOUNCE_PAIR:
            now_bounced = last.get(e) == "hard_bounce"
            if (ev == "hard_bounce") == now_bounced:
                continue                     # already bounced / nothing to clear (a clear needs a bounce before it)
            last[e] = ev
        elif (e, ev) in have and ev not in ("sent", "soft_bounce"):
            continue
        new.append(r)
    for e, ev, note, when in new[:20]:
        print(f"  {'ADD ' if apply else 'would add'} {e:40} {ev:15} {note}")
    if len(new) > 20:
        print(f"  ... and {len(new) - 20:,} more")
    skipped = len(rows) - len(new)
    if skipped:
        print(f"  {skipped:,} already saved (same address + event): skipped")
    if not apply:
        print(f"DRY RUN: {len(new):,} to add. Add them with --apply")
        return 0
    if new:
        with db.transaction():
            with db.cursor().copy("copy public.email_events (email, event, note, event_at) from stdin") as cp:
                for r in new:
                    cp.write_row(r)
        run_sql.log(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S}  OK      email_event.py: added {len(new)} email events")
    print(f"added {len(new):,}. The next email check applies them (worker, or: python email_validate.py --apply)")
    return len(new)


def main():
    C.utf8_console()
    ap = argparse.ArgumentParser(description="save bounces and do-not-contact addresses (email_events)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("add")
    a1.add_argument("email")
    a1.add_argument("event", choices=EVENTS)
    a1.add_argument("--note", default="")
    a1.add_argument("--apply", action="store_true")
    a2 = sub.add_parser("import")
    a2.add_argument("file")
    a2.add_argument("--apply", action="store_true")
    a3 = sub.add_parser("list")
    a3.add_argument("--event", choices=EVENTS)
    a = ap.parse_args()
    db = run_sql.connect()

    if a.cmd == "list":
        q = "select email, event, event_at, note from public.email_events" + (" where event = %s" if a.event else "") + \
            " order by event_at desc limit 500"
        rows = db.execute(q, (a.event,) if a.event else ()).fetchall()
        for e, ev, at, note in rows:
            print(f"  {at:%Y-%m-%d}  {ev:15} {e:40} {note}")
        print(f"{len(rows):,} shown (newest first, at most 500)")
        return
    if a.cmd == "add":
        e = clean(a.email)
        if not e:
            sys.exit(f"not an email address: {a.email!r}")
        add(db, [(e, a.event, a.note[:300], parse_when(""))], a.apply)
        return
    rows, bad = [], 0
    with open(a.file, encoding="utf-8-sig", newline="") as fh:
        for i, r in enumerate(csv.DictReader(fh), start=2):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
            e, ev = clean(r.get("email")), (r.get("event") or "").lower()
            if not e or ev not in EVENTS:
                bad += 1
                if bad <= 10:
                    print(f"  line {i}: skipped (email {r.get('email')!r}, event {r.get('event')!r})")
                continue
            try:
                when = parse_when(r.get("event_at"))
            except ValueError:
                bad += 1
                print(f"  line {i}: skipped (event_at {r.get('event_at')!r} is not a date)")
                continue
            rows.append((e, ev, (r.get("note") or "")[:300], when))
    print(f"read {len(rows):,} rows" + (f", {bad:,} skipped" if bad else ""))
    add(db, list(dict.fromkeys(rows)), a.apply)


if __name__ == "__main__":
    main()
