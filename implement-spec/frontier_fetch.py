"""The frontier reader's tracker reads: the listing and its second read, a
ticket's parent and the landed PRs. `frontier.py` re-exports what other
modules import. Reads only.
"""

import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import tracker as tracker_mod
from body_grammar import _parent_number

_CLOSES = re.compile(r"^[ \t]*Closes[ \t]+#(\d+)[ \t]*$", re.IGNORECASE | re.MULTILINE)


def fetch_landed(tracker, integration_branch):
    """The ticket numbers whose PR merged into `integration_branch`: each
    merged PR's bare `Closes #<n>` body lines, which a clump's PR carries
    once per ticket. GitHub's own closing references stay empty for a PR
    into a non-default branch, so the body is the record. Raises
    `TrackerError` when the list cannot be read."""
    return {
        int(n)
        for body in tracker.merged_bodies(integration_branch)
        for n in _CLOSES.findall(body)
    }


def fetch_parent(tracker, ticket, issue_of=None):
    """The parent issue of `ticket`, `None` when it has none. The tracker's
    sub-issue link first; none there means the body's parent line
    (`_parent_number`) is the fallback the tree writes where sub-issues are
    not enabled. Any other failure raises `TrackerError`: a call that did
    not answer is not an answer of "no parent". `issue_of` reads the issue a
    body line names (default `tracker.issue`)."""
    link = tracker.parent_link(ticket)
    if link is not None:
        return link
    parent = _parent_number(ticket.get("body") or "", tracker.repo)
    return None if parent is None else (issue_of or tracker.issue)(parent)


# Pause between the two listing reads: the lag #1897 saw was seconds long,
# so an immediate second read could meet the same stale listing.
# `FRONTIER_SETTLE_SECONDS` lets a test shorten it (drain's suite does, #1954:
# the pause cost every drain case 3 s per frontier read, ~17 min for the file).
SETTLE_SECONDS = float(os.environ.get("FRONTIER_SETTLE_SECONDS", 3.0))


def settled_listing(tracker, label):
    """The queue's issues, read twice (#1897): a listing taken right after a
    label edit has dropped a clear ticket from every bucket, then listed it
    seconds later. The reads are `SETTLE_SECONDS` apart. The second read wins for every ticket it lists. A ticket
    only the first listed is read on its own: it stays when still open and
    carrying `label`, and is dropped when it left the queue between the
    reads. A read that fails raises, so an unreadable ticket is never an
    absent one."""
    first = tracker.issues(label)
    time.sleep(SETTLE_SECONDS)
    second = tracker.issues(label)
    listed = {i["number"] for i in second}
    kept = list(second)
    for issue in first:
        if issue["number"] in listed:
            continue
        now = tracker.issue(issue["number"])
        state = now.get("state")
        if state not in ("open", "closed"):
            raise tracker_mod.TrackerError(
                f"issue #{issue['number']}: re-read answered state {state!r}"
            )
        if state == "open" and label in tracker_mod.labels(now):
            kept.append(now)
    return sorted(kept, key=lambda i: i["number"])
