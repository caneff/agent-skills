"""The open PR of a handed-over ticket that Chris relabelled `ready-for-agent`: `find` picks it
and `land` runs the checks and merge a built PR gets, with no worker (#2632). The contract:
`drain/CONTRACT.md`.
"""

import collections
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_errors
import drain_finish
import drain_shell
import drain_slices
import drain_tries
import drain_work
from scratch_run import one_line

# `tickets` are the open tickets the PR closes, with the anchor: the bundle.
Landing = collections.namedtuple("Landing", "anchor branch url tickets")


def _held_by(ctx, anchor, closes):
    """`(the bundle, the first ticket of closes that is human-held or None)`: the anchor and
    each other open ticket the PR closes that is ready, as drain's own hand-over left it. A
    claimed or otherwise held ticket is no part of it, so a failed landing never takes it."""
    bundle, held = [anchor], None
    for m in sorted(closes - {anchor}):
        view = drain_shell.issue_view(ctx, m, "state,labels")
        labels = drain_shell.labels_of(view)
        if view["state"].lower() != "open":
            continue
        if drain_config.HUMAN in labels:
            held = held or m
        elif drain_config.READY in labels and drain_config.CLAIMED not in labels:
            bundle.append(m)
    return bundle, held


def has_branch(ctx, branch):
    return bool(
        drain_shell.git(
            ["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=ctx.root,
            ok=(0, 1),
        )
    )


def find(ctx, queue, ended, want):
    """The `Landing` of the first queued plain ticket not in `ended` that drain handed to Chris
    and still holds a build of, whose branch has an open PR, else `None`. With `--anchor`
    (`want`) only that ticket is looked at. A PR that closes a ticket still `ready-for-human`, or
    that cannot be read, is not landed: one `kept:` line says why, and it stays."""
    for n, _, kind in queue:
        if kind != drain_config.TICKET or n in ended or want not in (None, n):
            continue
        workspace = drain_claims.kept_workspace(ctx, n, kind)
        if workspace and workspace.startswith("("):  # an unreadable run file
            continue
        branch = drain_slices.branch_of(n, kind)
        if not (workspace or has_branch(ctx, branch)):
            continue
        if not drain_claims.handed_over(ctx, n):
            continue
        held = drain_claims.held_by_other(ctx, n)
        if held:
            drain_claims.say_kept(n, f"{branch} is another backend's: {held}")
            continue
        try:
            pr = drain_shell.open_pr(ctx, branch)
            if not pr:
                continue
            refs = drain_shell.asked(
                ctx.tracker.pr_view, pr["number"], "closingIssuesReferences"
            )
            closes = {r["number"] for r in refs["closingIssuesReferences"]}
            tickets, held = _held_by(ctx, n, closes)
        except (drain_errors.DrainError, KeyError, TypeError) as exc:
            why = f"{branch} (its open PR could not be checked: {one_line(exc, 150)})"
        else:
            url = pr.get("url", "no url")
            if not held:
                return Landing(n, branch, url, tickets)
            why = f"{branch} has an open PR ({url}) and stays: #{held} is still {drain_config.HUMAN}"
        drain_claims.say_kept(n, why)
    return None


def land(ctx, landing, started, reran, tries):
    """`([result, ...], None)` or `(None, the failure's one-line reason)`, as `work`: the PR is
    verified and merged as a built one is and finished the same way. No worker is started or
    prompted, and a failure is not tried again."""
    anchor, branch = landing.anchor, landing.branch
    started[:] = landing.tickets
    drain_shell.say(
        f"landing: {drain_shell.refs(landing.tickets)}  {landing.url} (handed back by Chris)"
    )
    try:
        view = drain_work.verify_and_merge(
            ctx, branch, anchor, drain_config.TICKET, reran
        )
    except drain_errors.Deferred as exc:
        return [drain_work.defer(ctx, landing.tickets, exc)], None
    except drain_errors.DrainError as exc:
        failure = drain_work.failure_of(exc)
        tries.append(
            drain_tries.line(
                1,
                "landed the open PR, no worker started",
                "no new commit",
                [],
                one_line(failure, drain_config.REASON_CHARS),
            )
        )
        return None, failure
    return drain_finish.finish(ctx, anchor, branch, view), None
