#!/usr/bin/env python3
"""Keeps the repo's one standing ratchet ticket open (#2430,
`docs/agents/ratchet.md`). Run from the checkout root.

The loop (`flow/claude/OPERATIONS.md` § Adding a loop): the `Deploy` line of
`AGENTS.md` § End-to-end seam, triggers it after each merge. It reads the
exception list and the open issues, and writes at most one `ready-for-agent`
issue, which `drain` or a dispatch picks up; a human re-enters at that
ticket's PR, or at an `owed:` line. A lock on the list stops two runs on this
box filing at once, and an open issue carrying `MARKER` stops it filing again.

A failure prints an `owed:` line and exits 0: the merge's report carries the
line, and a missing ticket is no reason to stop a drain."""

import fcntl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
import tracker as issue_tracker

LIST = "tests/file-size-exceptions.txt"
MARKER = "<!-- ratchet -->"
TITLE = "Ratchet: remove one file-size exception"
LIMIT = 1000
BODY = f"""{MARKER}

**What.** Remove one entry from `{LIST}`: split that file so every piece is
under the cap, delete its line, change nothing else. Take the smallest listed
file that no other open ticket names.
`python3 tests/check-file-size.py --recipe <path>` says how to split it.

**Why.** `docs/agents/ratchet.md`: the list only shrinks, one entry per
ticket, and this ticket is refiled after it closes.

## Blocked by

- None — can start immediately.
"""


def entries(text):
    """The paths an exception list names: its lines but blanks and `#` ones."""
    return [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("#")]


def file_if_none_open(tracker):
    """What was done, in one line."""
    with Path(LIST).open() as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        if not entries(f.read()):
            return "ratchet: the exception list is empty, no ticket owed"
        issues = tracker.open_issues("number,body", LIMIT)
        for issue in issues:
            if MARKER in (issue.get("body") or ""):
                return f"ratchet: #{issue['number']} is already open"
        if len(issues) >= LIMIT:
            raise issue_tracker.TrackerError(
                f"the open-issue listing reached {LIMIT} and may be incomplete"
            )
        url = tracker.create_issue(TITLE, BODY, ["ready-for-agent"])
        return f"ratchet: filed {url}"


def run(tracker):
    try:
        print(file_if_none_open(tracker))
    except (OSError, issue_tracker.TrackerError) as exc:
        print(f"owed: ratchet ticket not filed: {' '.join(str(exc).split())}")
    return 0


def main():
    try:
        slug = shellcmd.origin_slug(".")
    except shellcmd.CmdError as exc:
        slug, why = None, str(exc)
    else:
        why = "origin is not a github.com remote"
    if not slug:
        print(f"owed: ratchet ticket not filed: {why}")
        return 0
    return run(issue_tracker.GhTracker(slug))


if __name__ == "__main__":
    sys.exit(main())
