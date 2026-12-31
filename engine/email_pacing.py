"""Pacing of the mailbox check (engine/sql/people_find_7.sql, table email_pacing).

Some mail providers (Microsoft 365 most of all) stop answering a company's addresses after about 20 questions in a
short time. Before the email checker takes the next job, held() says which company domains must wait:

  pacing       the provider's row says at most per_batch addresses of one domain in wait_minutes
               (a provider without a row uses the row 'other'; per_batch null = no limit)
  auto-safety  the last silent_after answers of the domain were all "no answer" (UNANSWERED): the domain waits
               silent_pause_minutes, then one job tries again

Only jobs whose addresses are all of ONE domain are held (a Find email job is one person of one company). A list of
many domains is never held: the mail server pauses of email_smtp.py handle those. A held job stays queued and its step
says why; nothing fails. Without the table (SQL not run yet) nothing is held.
"""
import datetime as dt

UNANSWERED = frozenset(("unknown", "not_probed", "blocked", "no_connect"))
LOOK_BACK = "1 day"                        # checks older than this never hold anything (the longest window is 1440 min)


def rule_of(rules, provider):
    """the pacing row of one provider: its own row, else 'other', else None"""
    return rules.get((provider or "").strip().lower()) or rules.get("other")


def held(rules, checks, now):
    """rules: {provider lower: (per_batch | None, wait_minutes, silent_after, silent_pause_minutes)}
    checks: [(domain, provider, checked_at, smtp_result)] of the last day. -> {domain: (until, why)}"""
    by_dom = {}
    for d, prov, at, res in checks:
        if d and at:
            by_dom.setdefault(d, (prov, []))[1].append((at, res or ""))
    out = {}
    for d, (prov, rows) in by_dom.items():
        r = rule_of(rules, prov)
        if not r:
            continue
        per_batch, wait, silent_after, pause = r
        until, why = None, ""
        if per_batch:
            win = [at for at, _ in rows if at > now - dt.timedelta(minutes=wait)]
            if len(win) >= per_batch:
                until, why = min(win) + dt.timedelta(minutes=wait), f"{prov or 'its mail server'}: {per_batch} addresses per {wait} min"
        if silent_after:
            last = sorted(rows, key=lambda x: x[0], reverse=True)[:silent_after]
            if len(last) >= silent_after and all(res in UNANSWERED for _, res in last):
                stop = last[0][0] + dt.timedelta(minutes=pause)
                if stop > now and (until is None or stop > until):
                    until, why = stop, f"the mail server did not answer {silent_after} times: safety pause {pause} min"
        if until and until > now:
            out[d] = (until, why)
    return out


def _dom(col):
    return f"split_part(lower({col}), '@', 2)"


def ready_jobs(db):
    """(ready, waiting): the queued jobs that may be taken now (None = no pacing: the table is missing, take any) and
    the ones that must wait {job id: step text}. A job queued after this look is in neither: it is looked at on the
    next poll (a job and its addresses written in one transaction become visible together, maybe after this look)"""
    if not db.execute("select to_regclass('public.email_pacing') is not null").fetchone()[0]:
        return None, {}
    queued = [r[0] for r in db.execute("select id from public.email_verify_jobs where status = 'queued' order by id limit 1000")]
    waiting = held_jobs(db)
    return [j for j in queued if j not in waiting], waiting


def held_jobs(db):
    """the queued jobs that must wait now: {job id: step text}. {} when nothing waits"""
    jobs = db.execute(f"""select i.job_id, min({_dom('i.email_raw')}), count(distinct {_dom('i.email_raw')})
                          from public.email_verify_items i
                          join public.email_verify_jobs j on j.id = i.job_id
                          where j.status = 'queued'
                          group by i.job_id order by i.job_id limit 500""").fetchall()
    one = {jid: d for jid, d, n in jobs if n == 1 and d}
    if not one:
        return {}
    rules = {p.strip().lower(): (b, w, s, sp) for p, b, w, s, sp in db.execute(
        "select provider, per_batch, wait_minutes, silent_after, silent_pause_minutes from public.email_pacing").fetchall()}
    if not rules:
        return {}
    rows = db.execute(f"""select {_dom('i.email_raw')}, coalesce(e.mx_provider, ''), i.checked_at, coalesce(i.smtp_result, ''), now()
                          from public.email_verify_items i
                          left join public.email_domains e on e.domain = {_dom('i.email_raw')}
                          where i.checked_at > now() - interval '{LOOK_BACK}' and {_dom('i.email_raw')} = any(%s)""",
                      (sorted(set(one.values())),)).fetchall()
    if not rows:
        return {}
    now = rows[0][4]
    wait = held(rules, [r[:4] for r in rows], now)
    out = {}
    for jid, d in one.items():
        if d in wait:
            until, why = wait[d]
            mins = max(1, int((until - now).total_seconds() // 60) + 1)
            out[jid] = f"waiting: {d} ({why}), next try in about {mins} min"
    return out


def mark_waiting(db, waiting):
    """write the step of the held jobs (only the ones whose text changed)"""
    for jid, step in waiting.items():
        db.execute("""update public.email_verify_jobs set step = %s
                      where id = %s and status = 'queued' and step is distinct from %s""", (step, jid, step))
