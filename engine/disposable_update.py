"""
Update the list of THROW-AWAY (disposable / temp mail) email domains: engine/lists/disposable_domains.txt.

Source: the curated, community-kept list github.com/disposable-email-domains/disposable-email-domains (CC0, public
domain), the same kind of list Verifalia / Kickbox use. It has few false hits on real businesses (checked on our
16,701 emails: 3 hits, all temp-mail domains). The much bigger auto-made list (github.com/disposable/...) flags real
domains (aapt.net.au, casinocanberra.com.au) and is NOT used.

    python disposable_update.py            DRY RUN: download, show what changes (nothing written)
    python disposable_update.py --apply    write engine/lists/disposable_domains.txt

email_rules.py reads the file at start (the domains written in its DISPOSABLE list count too). A domain that is the
business's own website domain is never called disposable. Run the email check afterwards to apply it.
"""
import argparse
import datetime as dt
import os
import re

import requests

import common as C

URL = "https://raw.githubusercontent.com/disposable-email-domains/disposable-email-domains/main/disposable_email_blocklist.conf"
ALLOW_URL = "https://raw.githubusercontent.com/disposable-email-domains/disposable-email-domains/main/allowlist.conf"
FILE = os.path.join(C.ENGINE, "lists", "disposable_domains.txt")
DOMAIN = re.compile(r"^(?=.{4,253}$)[a-z0-9-]+(\.[a-z0-9-]+)+$")
MIN_SIZE = 5000              # a much smaller download is a broken one: nothing is written


def read(path):
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        return {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}


def fetch(url, optional=False):
    r = requests.get(url, timeout=60)
    if optional and r.status_code == 404:
        return set()
    r.raise_for_status()
    return {ln.strip().lower() for ln in r.text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")}


def main():
    C.utf8_console()
    ap = argparse.ArgumentParser(description="update the disposable email domain list")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    new = {d for d in fetch(URL) if DOMAIN.match(d)} - fetch(ALLOW_URL, optional=True)
    if len(new) < MIN_SIZE:
        C.stop(f"only {len(new):,} domains downloaded (expected {MIN_SIZE:,}+): nothing written")
    old = read(FILE)
    added, gone = sorted(new - old), sorted(old - new)
    print(f"downloaded {len(new):,} domains; saved list {len(old):,}; added {len(added):,}, removed {len(gone):,}")
    for d in added[:10]:
        print(f"  + {d}")
    for d in gone[:10]:
        print(f"  - {d}")
    if not a.apply:
        print("DRY RUN: nothing written. Write it with --apply")
        return
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# throw-away email domains ({len(new):,}), from {URL}\n")
        fh.write(f"# CC0 (public domain). Updated {dt.date.today()} by engine/disposable_update.py\n")
        fh.write("\n".join(sorted(new)) + "\n")
    os.replace(tmp, FILE)
    print(f"written: {os.path.relpath(FILE, C.ROOT)}. Apply it with: python email_validate.py --apply")


if __name__ == "__main__":
    main()
