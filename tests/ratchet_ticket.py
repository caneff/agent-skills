#!/usr/bin/env python3
"""Keeps the repo's one standing ratchet ticket open (#2430,
`docs/agents/ratchet.md`). Run from the checkout root.

The loop (`flow/claude/OPERATIONS.md` § Adding a loop): the `Deploy` line
(`AGENTS.md` § End-to-end seam) triggers it after each merge. It reads the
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
import tracker_core

LIST = "tests/file-size-exceptions.txt"
MARKER = "<!-- ratchet -->"
TITLE = "Ratchet: {path}"
LIMIT = 1000
BODY = f"""{MARKER}

**What.** `{{path}}` is over the file-size cap and is the first owed entry in
`{LIST}`. This ticket is about that one file. There are two ways out.

1. **A sound split.** Split it so every piece is under the cap and delete its
   line from `{LIST}`. A split may make two reshapes and no others: repoint
   every caller to the piece that owns the name, and give a piece one entry
   point instead of exporting its steps. Behaviour does not change. The PR
   lists each new piece's imported names.
2. **Keep it whole.** The entry is kept whole: rewrite its line as
   `{{path}} # <reason>`. The reason names the seam that was tried and the
   names that would have crossed it.
   Anything larger than the two reshapes above means keep the file whole and
   file a design ticket.

`python3 tests/check-file-size.py --recipe {{path}}` says how to split it.

**Why.** `docs/agents/ratchet.md`: the list shrinks one named file per
ticket, and this ticket is refiled after it closes.

## Blocked by

- None — can start immediately.
"""


def entries(text):
    """`{path: reason}` for an exception list's lines but blanks and `#` ones,
    in list order. An owed entry is a bare path, its reason `None`; a
    kept-whole entry is `path # reason`. A `#` with nothing after it gives the
    reason `""`, which is not kept whole."""
    found = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        path, hash_, reason = line.partition("#")
        found[path.strip()] = reason.strip() if hash_ else None
    return found


def owed(listed):
    """The paths of `entries` that are not kept whole, in list order."""
    return [path for path, reason in listed.items() if not reason]


def file_if_none_open(tracker):
    """What was done, in one line."""
    with Path(LIST).open() as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        listed = entries(f.read())
        if not owed(listed):
            kind = "only kept-whole entries" if listed else "empty"
            return f"ratchet: the exception list is {kind}, no ticket owed"
        issues = tracker.open_issues("number,body", LIMIT)
        for issue in issues:
            if MARKER in (issue.get("body") or ""):
                return f"ratchet: #{issue['number']} is already open"
        if len(issues) >= LIMIT:
            raise tracker_core.TrackerError(
                f"the open-issue listing reached {LIMIT} and may be incomplete"
            )
        path = owed(listed)[0]
        url = tracker.create_issue(
            TITLE.format(path=path), BODY.format(path=path), ["ready-for-agent"]
        )
        return f"ratchet: filed {url}"


def run(tracker):
    try:
        print(file_if_none_open(tracker))
    except (OSError, tracker_core.TrackerError) as exc:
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
