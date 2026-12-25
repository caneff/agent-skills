"""What a spec's slices are, and the branch an anchor builds on: the reads `drain_claims`,
`drain_spec` and `drain_queue` all need, kept below the three so none imports another for them."""

import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_errors
import drain_shell
import frontier
import frontier_fetch
import tracker_core


def branch_of(n, kind):
    """The branch and workspace name `implement-dispatch` gives an anchor."""
    return f"{'spec' if kind == drain_config.SPEC else 'implement'}-{n}"


def is_slice(ctx, issue):
    """Whether `issue`'s parent is a spec, which then says when the slice is worked
    (`next_bundle`)."""
    try:
        parent = frontier.fetch_parent(ctx.tracker, issue)
    except tracker_core.TrackerError as exc:
        if drain_errors.is_malformed_parent(exc):
            return False
        raise drain_errors.DrainError(f"parent of #{issue['number']}: {exc}") from exc
    return bool(parent) and frontier.SPEC_LABEL in drain_shell.labels_of(parent)


def slices_of(ctx, spec):
    """The sub-issues of `spec`, open and closed, lowest first."""
    slices = drain_shell.asked(ctx.tracker.sub_issues, spec)
    if not slices:  # `--branch-only` counted at least one: an empty list is no answer
        raise drain_errors.DrainError(f"spec #{spec}: its sub-issues came back empty")
    return sorted(slices, key=lambda i: i["number"])


def unlanded(ctx, spec):
    """`({number: slice}, landed)`: the open slices of `spec` that no PR merged into its
    integration branch closes, and the numbers those PRs do close."""
    landed = drain_shell.asked(
        frontier_fetch.fetch_landed,
        ctx.tracker,
        branch_of(spec, drain_config.SPEC),
    )
    return {
        i["number"]: i
        for i in slices_of(ctx, spec)
        if i["state"] == "open" and i["number"] not in landed
    }, landed
