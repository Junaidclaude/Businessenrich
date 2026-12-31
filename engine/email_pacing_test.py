"""python engine/email_pacing_test.py: the pacing rules of email_pacing.held (no database)"""
import datetime as dt

import email_pacing as P

NOW = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
RULES = {"microsoft": (5, 15, 3, 30), "google": (20, 5, 3, 30), "other": (None, 15, 3, 30)}


def ago(m):
    return NOW - dt.timedelta(minutes=m)


def check(name, got, want):
    assert got == want, f"{name}: got {got!r}, want {want!r}"
    print("ok ", name)


def main():
    # Microsoft: 5 addresses in the last 15 min -> held until the oldest of them is 15 min old
    rows = [("porter.example", "Microsoft", ago(m), "rejected") for m in (2, 4, 6, 8, 10)]
    h = P.held(RULES, rows, NOW)
    check("microsoft 5 in 15 min held", set(h), {"porter.example"})
    check("held until oldest + 15", h["porter.example"][0], ago(10) + dt.timedelta(minutes=15))

    # 4 in the window (the 5th is older) -> free
    rows2 = rows[:4] + [("porter.example", "Microsoft", ago(20), "rejected")]
    check("microsoft 4 in window free", P.held(RULES, rows2, NOW), {})

    # other provider: no limit, answered -> free
    rows3 = [("sam.example", "own server", ago(1), "rejected") for _ in range(30)]
    check("other provider no limit", P.held(RULES, rows3, NOW), {})

    # safety: last 3 answers unanswered, newest 5 min ago -> 30 min pause
    rows4 = [("sam.example", "own server", ago(5), "unknown"), ("sam.example", "own server", ago(6), "not_probed"),
             ("sam.example", "own server", ago(7), "no_connect"), ("sam.example", "own server", ago(60), "rejected")]
    h4 = P.held(RULES, rows4, NOW)
    check("safety pause", h4["sam.example"][0], ago(5) + dt.timedelta(minutes=30))

    # safety: one of the last 3 answered -> free
    rows5 = rows4[:2] + [("sam.example", "own server", ago(7), "rejected")]
    check("one answer breaks safety", P.held(RULES, rows5, NOW), {})

    # safety pause over -> one job may try again
    rows6 = [(d, p, at - dt.timedelta(minutes=40), r) for d, p, at, r in rows4]
    check("safety pause over", P.held(RULES, rows6, NOW), {})

    # unknown provider name in lower/upper case and empty -> the 'other' row
    check("rule of Google", P.rule_of(RULES, "Google"), RULES["google"])
    check("rule of empty", P.rule_of(RULES, ""), RULES["other"])
    check("no other row", P.rule_of({"microsoft": RULES["microsoft"]}, "Zoho"), None)

    # silent_after 0 = safety off
    off = {"other": (None, 15, 0, 30)}
    check("safety off", P.held(off, rows4, NOW), {})
    print("all pacing tests passed")


if __name__ == "__main__":
    main()
