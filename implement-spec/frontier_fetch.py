"""The frontier reader's tracker reads: the listing and its second read, a
ticket's parent, the landed PRs and the edges behind a cross-repo ref.
`frontier.py` re-exports what other modules import. Reads only.
"""

import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import tracker_core
from body_grammar import _parent_number

# A closing line, as `implement-dispatch`'s `closed_numbers` reads it: one of
# GitHub's closing keywords opening the line, its `#<n>`, then any more joined
# by a comma or `and`. What follows the last number is ignored.
_KEYWORD = r"(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?):?[ \t]+"
_MORE = rf"(?:[ \t]*,[ \t]*(?:and[ \t]+)?|[ \t]+and[ \t]+)(?:{_KEYWORD})?#[0-9]+\b"
_CLOSES = re.compile(
    rf"^[ \t]*{_KEYWORD}#[0-9]+\b(?:{_MORE})*",
    re.IGNORECASE | re.MULTILINE | re.ASCII,
)
_NUMBER = re.compile(r"#([0-9]+)")


def closed_numbers(body):
    """The issue numbers `body`'s closing lines (`_CLOSES`) name."""
    return {int(n) for line in _CLOSES.findall(body) for n in _NUMBER.findall(line)}


def fetch_landed(tracker, integration_branch):
    """The ticket numbers whose PR merged into `integration_branch`: each
    merged PR's closing lines (`_CLOSES`), which a clump's PR carries once per
    ticket. GitHub's own closing references stay empty for a PR into a
    non-default branch, so the body is the record. Raises `TrackerError` when
    the list cannot be read."""
    return {
        n
        for body in tracker.merged_bodies(integration_branch)
        for n in closed_numbers(body)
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
            raise tracker_core.TrackerError(
                f"issue #{issue['number']}: re-read answered state {state!r}"
            )
        if state == "open" and label in tracker_core.labels(now):
            kept.append(now)
    return sorted(kept, key=lambda i: i["number"])


def cross_repo_open(issue, references, native_edges_of):
    """`(open ones, why)` of the cross-repo `references` in `issue`'s body, each
    answered by its native edge to that same issue. `why` names the ones no
    edge answers, whose state this reader has no other way to read, else it is
    empty. `native_edges_of` is `frontier.classify`'s, `None` included."""
    if not references:
        return [], ""
    named = ", ".join(references)
    if native_edges_of is None:
        return [], f"`Blocked by` names {named}, and no native edge was read"
    try:
        edges = native_edges_of(issue)
    except tracker_core.TrackerError as exc:
        return [], (
            f"`Blocked by` names {named}, and the native edges that would "
            f"answer it could not be read: {exc}"
        )
    # GitHub's owner and repo names ignore case
    states = {str(blocker).lower(): state for blocker, state in edges.items()}
    unmatched = [r for r in references if r.lower() not in states]
    if unmatched:
        return [], (
            f"`Blocked by` names {', '.join(unmatched)}, with no native edge "
            "to answer it (add one with `gh issue edit --add-blocked-by`)"
        )
    return [r for r in references if states[r.lower()] == "open"], ""
