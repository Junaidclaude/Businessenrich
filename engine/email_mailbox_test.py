"""Tests for email_mailbox.classify / pattern_of (no mailbox, no database). Run: python email_mailbox_test.py"""
import email

import email_mailbox as M

T = {"jane.smith@shop.example", "jsmith@shop.example", "jane@shop.example"}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += 0 if ok else 1
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"\n     got  {got!r}\n     want {want!r}"))


def msg(text):
    return email.message_from_string(text.lstrip())


def outcomes(m):
    return [(a, o) for a, o, _ in M.classify(m, T)]


# a standard delivery report (Google style): 5.1.1 = the address does not exist
DSN = """
From: Mail Delivery Subsystem <mailer-daemon@googlemail.example>
To: outreach@ours.example
Subject: Delivery Status Notification (Failure)
Date: Mon, 28 Dec 2026 10:00:00 +0000
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="b1"

--b1
Content-Type: text/plain

Address not found. Your message wasn't delivered to jane.smith@shop.example.

--b1
Content-Type: message/delivery-status

Reporting-MTA: dns; googlemail.example

Final-Recipient: rfc822; jane.smith@shop.example
Action: failed
Status: 5.1.1
Diagnostic-Code: smtp; 550-5.1.1 The email account that you tried to reach does not exist.

--b1--
"""
check("DSN 5.1.1 -> bounced", outcomes(msg(DSN)), [("jane.smith@shop.example", "bounced")])

# the same report, but refused as spam (5.7.1): the mailbox may exist -> nothing
check("DSN 5.7.1 spam -> nothing",
      outcomes(msg(DSN.replace("Status: 5.1.1", "Status: 5.7.1").replace(
          "550-5.1.1 The email account that you tried to reach does not exist.",
          "550 5.7.1 Message rejected as spam by policy"))), [])

# a delivery report for an address we did not guess -> nothing
check("DSN other address -> nothing", outcomes(msg(DSN.replace("jane.smith@shop.example", "x@other.example"))), [])

# a text-only bounce (Microsoft style), no delivery-status part
NDR = """
From: postmaster@outlook.example
To: outreach@ours.example
Subject: Undeliverable: Hello
Date: Mon, 28 Dec 2026 11:00:00 +0000
Content-Type: text/plain

Delivery has failed to these recipients or groups:
jsmith@shop.example
The email address you entered couldn't be found.
Remote Server returned '550 5.1.10 RESOLVER.ADR.RecipientNotFound; Recipient not found by SMTP address lookup'
"""
check("text bounce 5.1.10 -> bounced", outcomes(msg(NDR)), [("jsmith@shop.example", "bounced")])

# mailbox full / try later (4.2.2) -> nothing
SOFT = """
From: Mail Delivery System <MAILER-DAEMON@mx.shop.example>
Subject: Delivery Status Notification (Delay)
Date: Mon, 28 Dec 2026 12:00:00 +0000
Content-Type: text/plain

jane@shop.example: 452 4.2.2 The email account that you tried to reach is over quota. We will try again later.
"""
check("delay / mailbox full -> nothing", outcomes(msg(SOFT)), [])

# a text bounce that says blocked by policy -> nothing
BLOCK = """
From: Mail Delivery System <MAILER-DAEMON@mx.shop.example>
Subject: Undelivered Mail Returned to Sender
Date: Mon, 28 Dec 2026 12:00:00 +0000
Content-Type: text/plain

<jane@shop.example>: host mx.shop.example said: 550 Mailbox unavailable - your IP is on a block list (in reply to RCPT TO)
"""
check("blocked by a block list -> nothing", outcomes(msg(BLOCK)), [])

# a reply from a guessed address -> worked
REPLY = """
From: Jane Smith <Jane.Smith@shop.example>
To: outreach@ours.example
Subject: Re: Hello
Date: Tue, 29 Dec 2026 09:00:00 +0000
Content-Type: text/plain

Thanks, happy to talk.
"""
check("reply -> worked", outcomes(msg(REPLY)), [("jane.smith@shop.example", "worked")])
check("reply why", M.classify(msg(REPLY), T)[0][2], "reply")

OOO = REPLY.replace("Subject: Re: Hello", "Subject: Automatic reply: Hello\nAuto-Submitted: auto-replied")
check("out-of-office -> worked", M.classify(msg(OOO), T), [("jane.smith@shop.example", "worked", "out-of-office reply")])

# a mail from someone else at the same company -> nothing
check("other sender -> nothing", outcomes(msg(REPLY.replace("Jane.Smith@shop.example", "boss@shop.example"))), [])

# patterns (same as web/lib/emailFinder.ts)
check("pattern first.last", M.pattern_of("sam.porter", "Sam", "Porter"), "first.last")
check("pattern flast", M.pattern_of("sporter", "Sam", "Porter"), "flast")
check("pattern two first names", M.pattern_of("maryann.lee", "Mary Ann", "Lee"), "first.last")
check("pattern first only", M.pattern_of("chris", "Chris", ""), "first")
check("pattern accents", M.pattern_of("jose.garcia", "José", "García"), "first.last")
check("pattern none", M.pattern_of("sales", "Sam", "Porter"), "")
# your own combinations from the search form (the same as web/lib/emailFinder.ts)
check("pattern own f.l.last", M.pattern_of("s.p.porter", "Sam", "Porter"), "f.l.last")
check("pattern own last_f", M.pattern_of("porter_s", "Sam", "Porter"), "last_f")
check("pattern own f2l2", M.pattern_of("sapo", "Sam", "Porter"), "f2l2")
check("pattern own f3.last", M.pattern_of("sam.porter", "Samuel", "Porter"), "f3.last")
check("make f2l2", M.make_local("f2l2", "sam", "porter"), "sapo")
check("make f2l2 no last", M.make_local("f2l2", "sam", ""), "")
check("parts f2.l3", M.pattern_parts("f2.l3"), ["f2", ".", "l3"])
check("parts f4l4", M.pattern_parts("f4l4"), ["f4", "l4"])
check("parts f0 not a part", M.pattern_parts("f0"), None)
check("parts f1 -> f", M.pattern_parts("f1.le1"), ["f", ".", "le"])
check("pattern from the end", M.pattern_of("sa.rter", "Sam", "Porter"), "f2.le4")
check("make from the end", M.make_local("f2.le4", "sam", "porter"), "sa.rter")
OLD = {"first.last": "sam.porter", "first": "sam", "flast": "sporter", "firstlast": "samporter", "f.last": "s.porter",
       "first_last": "sam_porter", "firstl": "samp", "first.l": "sam.p", "last": "porter", "last.first": "porter.sam",
       "lastf": "porters", "first-last": "sam-porter", "lastfirst": "portersam"}
for k, v in OLD.items():
    check(f"make {k}", M.make_local(k, "sam", "porter"), v)
    check(f"pattern {k}", M.pattern_of(v, "Sam", "Porter"), k)
for bad in [".first", "first.", "first..last", "firstx", "", "jane", "first.last.f.l.first"]:
    check(f"not a pattern {bad!r}", M.pattern_parts(bad), None)

# a bounce and its cancel (email_validate.fold_events, rows oldest first)
import email_validate as V  # noqa: E402
a = "jane@shop.example"
check("bounce counts", V.fold_events([(a, "hard_bounce")])[a], {"hard_bounce"})
check("bounce then cleared", V.fold_events([(a, "hard_bounce"), (a, "bounce_cleared")])[a], set())
check("cleared then bounce again", V.fold_events([(a, "hard_bounce"), (a, "bounce_cleared"), (a, "hard_bounce")])[a],
      {"hard_bounce"})
check("cleared keeps do_not_contact", V.fold_events([(a, "do_not_contact"), (a, "hard_bounce"), (a, "bounce_cleared")])[a],
      {"do_not_contact"})
check("cleared alone", V.fold_events([(a, "bounce_cleared")])[a], set())

print("ALL TESTS PASSED" if not fails else f"{fails} FAILED")
raise SystemExit(1 if fails else 0)
