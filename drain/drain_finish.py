"""What a merged or closed bundle is recorded as, and the deploy after it. The contract:
`drain/CONTRACT.md`.
"""

import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_errors
import drain_merge
import drain_shell
import main_red
import scratch_run
import seam_deploy
import shellcmd
from scratch_run import one_line

# What a result is: a PR drain merged (or a commit that landed on main), or a
# close with no PR that no sha stands behind.
MERGED, CLOSED, UNVERIFIED, DEFERRED = "merged", "closed", "unverified", "deferred"
# A spec run that built what it could and idles with no PR because every slice left is
# blocked (#2317): no failed build, no hand-over.
WAITING = "waiting"
LANDED_LABEL, MOOT_LABEL = "(landed on main, no PR)", "moot (closed, no PR)"


def consecutive_failure_stop(ctx, failures, handed=()):
    """The stop reason once `failures` bundles in a row went to Chris, else `None`. `handed`
    is every bundle handed over so far, `(tickets, reason)`."""
    if failures < drain_config.MAX_CONSECUTIVE_FAILURES:
        return None
    red = [r for _, r in handed[-failures:] if isinstance(r, drain_errors.SeamReason)]
    on_main = list(dict.fromkeys(n for r in red for n in r.on_main))
    if on_main:
        only_pr = list(dict.fromkeys(n for r in red for n in r.only_pr))
        theirs = f"; red only on the PRs: {main_red.names(only_pr)}" if only_pr else ""
        return (
            f"{failures} bundles in a row went to Chris; already red on main: "
            f"{main_red.names(on_main)}{theirs} (fix main first). Logs in {ctx.log_dir}."
        )
    also = (
        " The gate command also exited non-zero on main; check main."
        if any(r.main_failed for r in red)
        else ""
    )
    return (
        f"{failures} bundles in a row went to Chris; the environment is the likelier "
        f"cause (auth, quota, herdr, implement-dispatch). Check `herdr agent list` and the "
        f"logs in {ctx.log_dir}.{also}"
    )


def closing_commit(ctx, n):
    """The sha of the commit that closed ticket `n`, `None` when it was closed
    by hand, as read from its last `closed` event. Raises `DrainError` when
    GitHub cannot say."""
    events = drain_shell.asked(ctx.tracker.closed_events, n)
    if not events:
        raise drain_errors.DrainError("it has no closed event")
    if "commit_id" not in events[-1]:
        raise drain_errors.DrainError("its closed event carries no commit_id field")
    return events[-1]["commit_id"]


def closes_commit(ctx, n):
    """The sha of the newest commit on the default branch whose message says
    `Closes #<n>` (or Fixes, Resolves), `None` when there is none. The light
    tier's worker closes by hand when the trailer did not fire, so a close
    with no commit on its event is moot only when no landed commit says it
    closed the ticket either. Raises `DrainError` when git cannot say."""
    pattern = rf"\b(closes|fixes|resolves) #{n}([^0-9]|$)"
    try:
        found = drain_shell.git(
            ["log", "-n1", "--format=%H", "-i", "-E", f"--grep={pattern}", ctx.default],
            cwd=ctx.root,
        )
    except drain_errors.DrainError as exc:
        raise drain_errors.DrainError(
            f"git log on {ctx.default} failed: {one_line(exc, 100)}"
        ) from None
    return found or None


def close_outcome(ctx, n, fetch_failed=""):
    """`(label, sha)` for ticket `n`, closed with no PR: landed on main with
    the commit that closed it, moot when nothing but a hand closed it, or
    unverified with the reason, which carries no sha. An answer that cannot be
    read is never read as either of the others: after a failed fetch (`fetch_failed`
    is its one-line reason) the local main may predate the landing, so an absent
    `Closes` commit is unverified, never moot."""
    try:
        commit = closing_commit(ctx, n)
    except (drain_errors.DrainError, KeyError, TypeError, ValueError) as exc:
        return f"closed, no PR (landing not verified: {one_line(exc, 100)})", None
    if commit is None:
        try:
            commit = closes_commit(ctx, n)
        except drain_errors.DrainError as exc:
            return f"closed, no PR (landing not verified: {one_line(exc, 100)})", None
        if commit:
            return LANDED_LABEL, commit
        if fetch_failed:
            return (
                f"closed, no PR (landing not verified: fetch failed, {fetch_failed})",
                None,
            )
        return MOOT_LABEL, None
    try:
        on_main = shellcmd.git(
            ["merge-base", "--is-ancestor", commit, ctx.default],
            cwd=ctx.root,
            ok=(0, 1),
        )
    except shellcmd.CmdError as exc:
        return (
            f"closed, no PR (landing not verified: could not check closing commit {commit[:8]}: "
            f"{one_line(exc, 80)})"
        ), None
    if on_main.returncode == 1:
        return (
            f"closed, no PR (landing not verified: closing commit {commit[:8]} is not on {ctx.default})",
            None,
        )
    return LANDED_LABEL, commit


def finish_closed(ctx, branch, tickets):
    """The worker closed every ticket and opened no PR: `merge-cleanup` is all
    that is left, the controller's step in a spec run. Each ticket is recorded as
    what closed it (`close_outcome`), never as main's current tip: a ticket
    closed as moot has no landing, and the tip is another ticket's commit.
    One result per distinct outcome; the cleanup note rides on the first."""
    notes, fetch_failed = drain_merge.cleanup_notes(ctx, branch), ""
    try:
        drain_shell.git(["fetch", "-q", "origin"], cwd=ctx.root)
    except drain_errors.DrainError as exc:
        fetch_failed = one_line(exc, 100)
        notes.append(f"fetch failed: {fetch_failed}")
    groups = {}
    for n in sorted(tickets):
        groups.setdefault(close_outcome(ctx, n, fetch_failed), []).append(n)

    def outcome_of(label, sha):
        return MERGED if sha else CLOSED if label == MOOT_LABEL else UNVERIFIED

    results = [
        {
            "tickets": ts,
            "via": label,
            "sha": sha or "",
            "note": "",
            "outcome": outcome_of(label, sha),
        }
        for (label, sha), ts in groups.items()
    ]
    results[0]["note"] = "; ".join(notes)
    return results


def finish(ctx, anchor, branch, view, kind):
    """After the merge: the squash sha, `merge-cleanup`, and the tickets the
    agent claimed that the PR did not close back to the queue. A step that
    fails is a note on a merged PR, never a reason to build again."""
    notes, sha = [], view["headRefOid"]
    try:
        sha = drain_shell.asked(ctx.tracker.pr_view, view["number"], "mergeCommit")[
            "mergeCommit"
        ]["oid"]
    except (drain_errors.DrainError, KeyError, TypeError) as exc:
        notes.append(f"squash sha unread, head shown: {one_line(exc, 100)}")
    notes += drain_merge.cleanup_notes(ctx, branch, view["number"])
    try:
        for n in set(drain_claims.bundle_of(ctx, anchor, kind)) - set(view["closes"]):
            drain_shell.relabel(ctx, n, drain_config.READY)
    except drain_errors.DrainError as exc:
        notes.append("releasing unclosed tickets failed: " + one_line(exc, 150))
    return [
        {
            "tickets": view["closes"],
            "via": view["url"],
            "sha": sha,
            "note": "; ".join(notes),
            "outcome": MERGED,
            "deploy": deploy_after_merge(ctx, view["before"], branch),
        }
    ]


# How long a deploy may run, and how many of its last output lines the progress
# file keeps.
DEPLOY_SECONDS = seam_deploy.DEPLOY_SECONDS
DEPLOY_TAIL = 15


def main_sha(ctx):
    """Current main's sha as last fetched, `None` when git cannot say; it only
    matters to a repo that declares a deploy, so it never fails a bundle."""
    try:
        return drain_shell.git(["rev-parse", ctx.default], cwd=ctx.root)
    except drain_errors.DrainError:
        return None


def deploy_after_merge(ctx, before, branch=""):
    """`None` when the repo declares no `Deploy` line (#1726); else a dict
    `{command, status, tail, owed, why}`, `why` empty when the deploy exited 0:
    main fast-forwarded in the primary checkout, then the command run there with
    `{before}` (main's sha just before this merge) substituted. `owed` is every
    output line starting with one of the repo's markers, case ignored. A
    section that cannot be read, a checkout that cannot fast-forward, a
    `before` that was unread and a deploy that exits non-zero or passes the
    wall clock all have a `why`, never "no deploy" (class 1). The declaration
    is read from main after the merge, as the seam's command is read from
    current main; a failed fetch is a `why` whether or not the last fetched main
    declares a deploy, since the merged PR may be the one adding the first."""

    def failed(why, command="", status=None):
        return {
            "command": command,
            "status": status,
            "tail": [],
            "owed": [],
            "why": why,
        }

    fetched = None
    try:
        drain_shell.git(["fetch", "-q", "origin"], cwd=ctx.root)
    except drain_errors.DrainError as exc:
        fetched = f"git fetch failed: {one_line(exc, 150)}"
    deploy, why = seam_deploy.deploy_of(ctx.root, ctx.default)
    if why:
        return failed(f"the deploy declaration cannot be read: {why}")
    if (
        fetched
    ):  # before "no deploy": the stale main may predate the PR's own `Deploy` line
        return failed(
            f"{fetched}, so main was not fast-forwarded and its deploy declaration is unread",
            deploy.command if deploy else "",
        )
    if deploy is None:
        return None
    local = ctx.default.split("/", 1)[-1]  # `ctx.default` is `origin/<branch>`
    try:
        if drain_shell.git(["branch", "--show-current"], cwd=ctx.root) != local:
            return failed(
                f"the primary checkout is not on {local}, so it was not fast-forwarded",
                deploy.command,
            )
        drain_shell.git(["merge", "--ff-only", "-q", ctx.default], cwd=ctx.root)
    except drain_errors.DrainError as exc:
        return failed(
            f"could not fast-forward the primary checkout: {one_line(exc, 150)}",
            deploy.command,
        )
    if before is None:
        return failed(
            "main's sha before the merge was unread, so `{before}` has no value",
            deploy.command,
        )
    command = deploy.command.replace("{before}", before)
    drain_shell.say_where("step", "deploy", branch, "deploy limit", DEPLOY_SECONDS)
    try:
        status, text = scratch_run.run_group(
            ["sh", "-c", command], ctx.root, DEPLOY_SECONDS
        )
    except scratch_run.ScratchError:
        return failed(
            f"timed out after {DEPLOY_SECONDS:g} s (its process group was killed, its output dropped)",
            command,
        )
    except OSError as exc:
        return failed(f"could not start: {one_line(exc, 100)}", command)
    lines = text.splitlines()
    return {
        "command": command,
        "status": status,
        "tail": lines[-DEPLOY_TAIL:],
        "owed": seam_deploy.owed_lines(deploy, lines),
        "why": f"exited {status}" if status else "",
    }


def say_deploy(result):
    """The deploy's command, exit status and output tail as progress lines,
    and the stop reason when it failed, else `None`."""
    deploy = result.get("deploy")
    if not deploy:
        return None
    outcome = (
        "no exit status" if deploy["status"] is None else f"exit {deploy['status']}"
    )
    drain_shell.say(
        f"deploy {drain_shell.refs(result['tickets'])}: `{deploy['command']}` -> {outcome}"
        + (f"  ({deploy['why']})" if deploy["why"] else "")
    )
    for line in deploy["tail"]:
        drain_shell.say(f"deploy output: {line}")
    return (
        f"deploy {deploy['why']} after merging {result['via']} ({drain_shell.refs(result['tickets'])})"
        if deploy["why"]
        else None
    )
