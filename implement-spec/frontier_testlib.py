"""Shared fixtures of the frontier and body-grammar tests: ticket objects and the
`frontier(repo, label)` seam with its tracker faked. No network.
"""
# test-only: the frontier suites'

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import tracker as T
import tracker_memory


def issue(
    number,
    *,
    title=None,
    body="",
    assignees=(),
    labels=("ready-for-agent",),
    blocked_by=None,
    total_blocked_by=None,
    pull_request=False,
):
    """One GitHub REST issue object, trimmed to the fields the reader reads.

    `blocked_by` / `total_blocked_by` are the native dependency counts;
    leaving both out is a ticket the tracker holds no dependency data for,
    which is what every pre-dependencies repo looks like.
    """
    out = {
        "number": number,
        "title": title or f"ticket {number}",
        "state": "open",
        "body": body,
        "assignees": [{"login": a} for a in assignees],
        "labels": [{"name": name} for name in labels],
    }
    if blocked_by is not None or total_blocked_by is not None:
        out["issue_dependencies_summary"] = {
            "blocked_by": blocked_by or 0,
            "total_blocked_by": total_blocked_by
            if total_blocked_by is not None
            else (blocked_by or 0),
        }
    if pull_request:
        out["pull_request"] = {"url": "https://example/pr"}
    return out


def read(issues, states=None, parents=None, landed=None, native=None, asked=None):
    """`frontier(repo, label)` over a fixture list, with blocker states from a
    dict instead of the tracker. A number missing from `states` is a blocker
    whose state could not be read.

    `parents` maps a ticket number to its parent issue object, `None` for a
    ticket with no parent, or an exception to raise for a parent that could
    not be read. A ticket missing from it has no parent, which is what every
    ticket in the cases that predate slices looks like.

    `landed` maps a `spec-<p>` branch to the ticket numbers whose PR merged
    into it (an exception for a lookup that fails); `native` maps a ticket
    number to its open native blockers, or to `{blocker: state}` to name closed
    ones too (an exception for a list that could not be read). `asked` collects
    the integration branches looked up."""
    broken, stored = {}, {}
    for number, state in (states or {}).items():
        stored[number] = {"number": number, "state": state, "labels": []}
    for number, answer in (parents or {}).items():
        if isinstance(answer, Exception):
            broken[f"parent_link:{number}"] = str(answer)
        elif answer is not None:
            stored[answer["number"]] = answer
            stored[number] = {
                "number": number,
                "state": "open",
                "labels": [],
                "parent": answer["number"],
            }
    for number, answer in (native or {}).items():
        if isinstance(answer, Exception):
            broken[f"native_edges:{number}"] = str(answer)
        else:
            stored[number] = {
                **stored.get(number, {"number": number, "state": "open", "labels": []}),
                "blockers": answer,
            }
    merged = {}
    for branch, answer in (landed or {}).items():
        if isinstance(answer, Exception):
            broken[f"merged_bodies:{branch}"] = str(answer)
        else:
            merged[branch] = ["".join(f"Closes #{n}\n" for n in answer)]

    class Listed(tracker_memory.MemoryTracker):
        def issues(
            self, label
        ):  # these tests are of classification, not of the label query
            return issues

        def merged_bodies(self, base):
            if asked is not None:
                asked.append(base)
            return super().merged_bodies(base)

    return F.frontier(
        "owner/repo",
        "ready-for-agent",
        tracker=Listed(list(stored.values()), merged=merged, broken=broken),
    )


def as_stdout(run):
    """`run`, a `gh_json` stand-in, as the adapter's `gh` stdout seam."""
    return lambda args: json.dumps(run(args))


def gh_tracker(run):
    """The gh adapter over `run`, a `gh_json` stand-in."""
    return T.GhTracker("owner/repo", run=as_stdout(run))


def gh_frontier(issues, run=None, state="closed", landed=None):
    """`frontier` over the gh adapter with `run` for its api calls, the listing and blocker state
    fixed: the parent and landed lookups are what these tests exercise."""

    class Fake(T.GhTracker):
        def issues(self, label):
            return issues

        def state(self, number):
            return state

        def merged_bodies(self, base):
            return landed(base) if landed else []

    return F.frontier(
        "owner/repo",
        "ready-for-agent",
        tracker=Fake("owner/repo", run=run and as_stdout(run)),
    )


def numbers(bucket):
    return [entry["number"] for entry in bucket]


# Every bucket empty: what a ticket that is off the frontier altogether
# leaves behind. Spelled out rather than derived, so a bucket added without
# a thought about the off-the-frontier cases fails here.
EMPTY = {
    "unblocked": [],
    "blocked": [],
    "upstream": [],
    "unresolved": [],
    "spec": [],
    "slice": [],
    "stranded": [],
}


NO_BLOCKERS = "Blocked by: None"


def spec_parent(number=483, labels=("spec",)):
    """The parent issue as `/issues/<n>/parent` answers: a full issue object.
    Its labels omit the queried one by default, the shape a real spec
    parent had: it carried `spec` and no `ready-for-agent`."""
    out = issue(number, labels=labels)
    out["repository_url"] = "https://api.github.com/repos/owner/repo"
    return out


def blocker(number, state="open", repo="owner/repo"):
    return {
        "number": number,
        "state": state,
        "repository_url": f"https://api.github.com/repos/{repo}",
    }


def native_run(*pages):
    """A `gh_json` stand-in answering the native blocker list with `pages`."""

    def run(args):
        assert "--paginate" in args and "--slurp" in args, args
        return list(pages)

    return run


def ticket(number, **kw):
    """A clear, unblocked ticket: the native summary says every blocker closed."""
    return issue(number, blocked_by=0, total_blocked_by=2, **kw)
