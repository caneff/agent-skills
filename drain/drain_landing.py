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
import drain_tries
import drain_work
from scratch_run import one_line

# `tickets` are the open tickets the PR closes, with the anchor: the bundle.
Landing = collections.namedtuple("Landing", "anchor branch url tickets")


def _held_by(ctx, closes):
    """`(open tickets of closes, the first of them that is human-held or None)`."""
    open_, held = [], None
    for m in sorted(closes):
        view = drain_shell.issue_view(ctx, m, "state,labels")
        if view["state"].lower() != "open":
            continue
        open_.append(m)
        if held is None and drain_config.HUMAN in drain_shell.labels_of(view):
            held = m
    return open_, held


def find(ctx, queue, ended, told):
    """The `Landing` of the first queued plain ticket not in `ended` whose kept workspace holds
    a hand-over and whose branch has an open PR, else `None`. A PR that closes a ticket still
    `ready-for-human`, or that cannot be read, is not landed: one `kept:` line (`told` holds
    those said) names why, and it stays."""
    for n, _, kind in queue:
        if kind != drain_config.TICKET or n in ended:
            continue
        workspace = drain_claims.kept_workspace(ctx, n, kind)
        if (
            not workspace
            or workspace.startswith("(")
            or not drain_claims.handed_over(ctx, n)
        ):
            continue
        branch = drain_claims.branch_of(n, kind)
        try:
            pr = drain_shell.open_pr(ctx, branch)
            if not pr:
                continue
            refs = drain_shell.asked(
                ctx.tracker.pr_view, pr["number"], "closingIssuesReferences"
            )
            tickets, held = _held_by(
                ctx, {r["number"] for r in refs["closingIssuesReferences"]} | {n}
            )
        except (drain_errors.DrainError, KeyError, TypeError) as exc:
            why = f"its open PR could not be read: {one_line(exc, 150)}"
        else:
            if not held:
                return Landing(n, branch, pr.get("url", "no url"), tickets)
            why = f"has an open PR ({pr.get('url', 'no url')}) and stays: #{held} is still {drain_config.HUMAN}"
        if (n, why) not in told:
            told.add((n, why))
            drain_shell.say(f"kept: #{n} {branch} {why}")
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
        reason = drain_work.failure_reason(exc)
        tries.append(
            drain_tries.line(
                1,
                "landed the open PR, no worker started",
                "no new commit",
                [],
                one_line(reason, drain_config.REASON_CHARS),
            )
        )
        if isinstance(exc, drain_errors.DoorHold):
            reason = drain_errors.DoorReason(reason)
        return None, reason
    return drain_finish.finish(ctx, anchor, branch, view), None
