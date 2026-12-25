"""One bundle's run (resume, nudge, `work`, the hand-off to Chris), and the queue survey
and lines the top loop prints around it. The contract: `drain/CONTRACT.md`.
"""

import collections
import dataclasses
import shlex
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_finish
import drain_merge
import drain_queue
import drain_seam
import drain_session
import drain_shell
import drain_spec
import drain_tries
import drain_worker
import pr_settle
import runfile
import tracker_core
from scratch_run import one_line


def nudge_text(reason, pr_up, kind, conflict_with=None):
    """`conflict_with` is the base branch when the failure is a merge conflict with it."""
    head = "Unattended drain, no controller: "
    if pr_up:
        fix = (
            f"Merge `{conflict_with}` into the PR branch (fetch first), resolve the conflict, fix "
            "anything else that failure names, rerun the covering tests, then push once, last. If "
            "it cannot be resolved without a ruling from Chris, push nothing, "
            "say which ruling in a one-line comment on the PR, and go idle. Send no messages."
            if conflict_with
            else "Fix that, push to the PR branch, and send no messages."
        )
        return head + f"the PR is up but drain's check of it failed: {reason} {fix}"
    return (
        head
        + f"the PR is not up yet ({reason}). {drain_worker.FINISH[kind]}. "
        + f"{drain_worker.NO_PR_STEP} Send no messages."
    )


def nudge(ctx, agent, branch, reason, kind, conflict_with=None):
    """Prompt the worker with why the last try failed and wait for it to start
    working, so the next look at it is not the idle it was in before the prompt."""
    pr_up = bool(drain_shell.open_pr(ctx, branch))
    text = nudge_text(reason, pr_up, kind, conflict_with)
    drain_worker.prompt_agent(
        ctx, agent, drain_dispatch.via_host(text, drain_config.backend_of(ctx))
    )


def title_of(ctx, n):
    try:
        return one_line(drain_shell.issue_view(ctx, n, "title")["title"], 100)
    except (drain_errors.DrainError, KeyError, TypeError):
        return "(title unread)"


def announce(ctx, anchor, tickets):
    """The `bundle started:` line: every ticket with its title and the worker's
    host session, said the moment the bundle's worker exists."""
    drain_shell.say(
        "bundle started: "
        + "; ".join(f"#{n} {title_of(ctx, n)}" for n in tickets)
        + f"  host session {drain_dispatch.host_name(ctx)}"
    )


def chris_lines(ctx, branch, view):
    """The merge, deploy and cleanup lines of a PR handed to Chris to merge
    (`drain/CONTRACT.md`; no live controller session stays open to run
    cleanup after his merge)."""
    root = shlex.quote(ctx.root)
    return (
        "Nothing failed, the merge is yours: "
        f"`! gh pr merge {view['number']} --repo {ctx.repo} --squash "
        f"--match-head-commit {view['headRefOid']}` then "
        f"`! cd {root} && git pull --ff-only && python3 "
        "~/.agents/skills/implement/selector_check.py deploy --root . "
        f"--before {view['before']}` then "
        f"`! {drain_merge.cleanup_line(ctx, branch)}`"
    )


def has_open_pr(ctx, n):
    """Whether ticket `n`, chosen for another's bundle, is left out of it: its branch has an
    open PR, or that could not be read."""
    try:
        return bool(drain_claims.kept_for_pr(ctx, n, drain_config.TICKET))
    except drain_errors.ReadFailed as exc:
        drain_shell.say(f"left out of the bundle: #{n} {exc}")
        return True


def note_bundle(ctx, bundle, others):
    numbers = " ".join(str(n) for n in bundle)
    drain_shell.asked(
        ctx.tracker.comment,
        bundle[0],
        drain_config.status(
            f"{drain_config.BUNDLE_NOTE} {numbers} {drain_config.count_note(len(others))}"
        ),
    )


def _start_bundle(ctx, anchor, branch, others, kind, bundle):
    """Choose a bundle (for a ticket) and dispatch it, withdrawing the anchor note on failure."""
    try:
        if drain_config.backend_of(ctx) == drain_config.AGY:
            drain_session.agy_preconditions()
        if kind == drain_config.TICKET:
            drain_shell.say_where(
                "step", "choose", branch, "chooser limit", drain_config.CHOOSER_SECONDS
            )
            log = str(
                Path(ctx.log_dir, f"{drain_merge.repo_slug(ctx)}-{branch}-choose.log")
            )
            chosen, why = drain_dispatch.choose_bundle(ctx, anchor, others, log)
            bundle[:] = [anchor, *(n for n in chosen[1:] if not has_open_pr(ctx, n))]
            if why:
                drain_shell.asked(
                    ctx.tracker.comment,
                    anchor,
                    drain_config.status(
                        f"{drain_config.CHOOSER_NOTE} #{anchor} alone: {why}"
                    ),
                )
            note_bundle(ctx, bundle, others)
        if ctx.spec and not drain_config.into_spec(ctx):
            drain_spec.post_closing_check(ctx, anchor)
        if kind == drain_config.SPEC:
            drain_spec.dispatch_finish(ctx, anchor)
        else:
            try:
                drain_dispatch.dispatch(ctx, bundle)
            except drain_errors.TicketRefused as exc:
                if len(bundle) == 1:
                    raise
                # it may be about another ticket of the bundle: ask for the anchor alone. A new
                # anchor note, since `noted` reads every bundle note after the latest one
                drain_shell.say(f"refused: {drain_shell.refs(bundle)} {exc}")
                drain_claims.withdraw_anchor(ctx, anchor, refused=True)
                if not drain_claims.note_anchor(ctx, anchor, kind):
                    raise
                bundle[:] = [anchor]
                note_bundle(ctx, bundle, others)
                drain_dispatch.dispatch(ctx, bundle)
    except drain_errors.TicketRefused:
        drain_claims.withdraw_anchor(ctx, anchor, refused=True)
        raise
    except (drain_errors.ReadFailed, drain_errors.DrainStop, drain_errors.DrainError):
        drain_claims.withdraw_anchor(ctx, anchor)
        raise


def verify_and_merge(ctx, branch, anchor, kind, reran):
    """The settled, verified and merged PR's view of `branch`, with `before` (main's sha just
    before the merge, for the deploy, #1726). A merge refused to a one-way door is a `DoorHold`
    carrying Chris's lines."""
    view = drain_merge.verify_pr(ctx, branch, anchor, kind, reran)
    # `{before}` of the deploy (#1726): main may have moved during the checks
    drain_shell.git(["fetch", "-q", "origin"], cwd=ctx.root)
    view["before"] = drain_finish.main_sha(ctx)
    drain_shell.say_where("step", "merge", branch)
    try:
        drain_merge.merge(ctx, view)
    except pr_settle.OneWayError as exc:
        raise drain_errors.DoorHold(
            f"{view['url']} {exc}. {chris_lines(ctx, branch, view)}"
        ) from exc
    except pr_settle.SettleError as exc:
        raise drain_merge.unsettled(exc, view["url"]) from exc
    return view


def failure_of(exc):
    """The `Failure` of a failed try: its one-line text, and a door hold's or red seam's facts."""
    text = one_line(
        exc,
        drain_config.VISUAL_REASON_CHARS
        if isinstance(
            exc,
            (drain_errors.VisualHold, drain_errors.DoorHold, drain_errors.SeamRed),
        )
        else drain_config.REASON_CHARS,
    )
    if isinstance(exc, drain_errors.SeamRed):
        return drain_errors.Failure(
            text,
            on_main=tuple(exc.on_main),
            only_pr=tuple(exc.only_pr),
            main_failed=exc.main_failed,
        )
    return drain_errors.Failure(text, door=isinstance(exc, drain_errors.DoorHold))


def failed_try(
    ctx, exc, branch, bundle, started, tries, attempt, did, since, last, mixed, counts
):
    """`(failure, final)` for a try that raised the `DrainError` `exc`: its line is appended to
    `tries`, and the bundle is announced if no try got that far. `final` says no second try is
    owed: an `IdleAfterResume`, a `Hold`, a second `Conflict`, or a mixed-backend PR (never
    cross-backend nudge). `counts` is `((resumed_agents, restarted, reran), (the sizes
    those had before the try))`."""
    failure = failure_of(exc)
    (resumed_agents, restarted, reran), (prompted, started_again, reruns) = counts
    also = []
    if len(resumed_agents) > prompted:
        also.append("prompted it to continue while idle with no PR")
    if len(restarted) > started_again:
        also.append("restarted its host session")
    if len(reran) > reruns:
        also.append("re-ran its failed checks")
    tries.append(
        drain_tries.line(
            attempt,
            did,
            drain_tries.commits(ctx, branch, since),
            also,
            one_line(failure, drain_config.REASON_CHARS),
        )
    )
    if not started:  # a failure before the announce (a dispatch that failed after the claim): the bundle was still worked
        announce(ctx, bundle[0], bundle)
        started[:] = bundle
    again = isinstance(exc, drain_errors.Conflict) and last > 2
    if again:
        failure = dataclasses.replace(
            failure,
            text=failure.text
            + " after a fix round; if its worker needs a ruling, its comment on the "
            "PR says which",
        )
    final = (
        mixed
        or again
        or isinstance(exc, (drain_errors.IdleAfterResume, drain_errors.Hold))
    )
    return failure, final


def work(ctx, anchor, others, resumed, started, kind, reran, tries=None):
    """`([result, ...], None)` or `(None, the last failure's `Failure`)`;
    appends the bundle's tickets to `started` once its worker exists.
    Attempt 1 starts the worker (a resumed bundle finds it or its PR already
    there); a later one prompts the same worker with the last failure's reason,
    since its workspace exists and a second dispatch would refuse it. The first
    `Conflict` adds a try, its fix round, and a second one ends the tries. Each
    failed try appends its line to `tries`, for the hand-over comment. `reran` is
    the drain's set of heads whose failed checks were re-run."""
    branch, agent, failure, bundle = (
        drain_claims.branch_of(anchor, kind),
        drain_dispatch.host_name(ctx),
        drain_errors.Failure(""),
        [anchor],
    )
    resumed_agents, restarted = set(), set()
    # The worker's branch and agent are named for the lowest ticket in the
    # bundle, so every ticket bundled with the anchor is a higher number.
    others = [t for t in others if t[0] > anchor]
    tries = [] if tries is None else tries
    try:
        mixed = bool(
            resumed
            and kind == drain_config.TICKET
            and drain_claims.other_backend_clump(ctx, branch)
        )
    except runfile.RunFileError as exc:
        return None, drain_errors.Failure(
            f"a run file cannot be read: {one_line(exc, 150)}"
        )
    attempt, last = 1, 2
    conflict = None  # the `Conflict` whose fix round is not over
    unmoved = None  # the PR head that only a push can fix, while that push is awaited
    while attempt <= last:
        did = (
            f"prompted with try {attempt - 1}'s failure"
            if attempt > 1
            else "resumed the worker already there"
            if resumed
            else "started the worker"
        )
        since = drain_tries.head(ctx, branch)
        prompted, reruns, started_again = (
            len(resumed_agents),
            len(reran),
            len(restarted),
        )
        try:
            if attempt > 1:
                why = str(conflict) if conflict else str(failure)
                nudge(ctx, agent, branch, why, kind, conflict and ctx.default)
            elif not resumed:
                _start_bundle(ctx, anchor, branch, others, kind, bundle)
            tickets = [anchor, *sorted(drain_claims.noted(ctx, anchor))]
            if attempt == 1:
                announce(ctx, anchor, tickets)
                started[:] = tickets
            if (
                drain_worker.wait_for_worker(
                    ctx,
                    branch,
                    agent,
                    tickets,
                    kind=kind,
                    resumed=resumed_agents,
                    restarted=restarted,
                    unmoved=unmoved,
                )
                == "closed"
            ):
                return drain_finish.finish_closed(ctx, branch, tickets), None
            conflict = unmoved = None  # the worker pushed, or its grace is over
            view = verify_and_merge(ctx, branch, anchor, kind, reran)
        except drain_errors.Deferred as exc:
            return [defer(ctx, tickets, exc)], None
        except drain_errors.DrainError as exc:
            failure, final = failed_try(
                ctx,
                exc,
                branch,
                bundle,
                started,
                tries,
                attempt,
                did,
                since,
                last,
                mixed,
                ((resumed_agents, restarted, reran), (prompted, started_again, reruns)),
            )
            if final:
                return None, failure
            if isinstance(exc, drain_errors.Conflict):
                conflict, last = exc, 3
            if isinstance(exc, (drain_errors.Conflict, drain_errors.SeamRed)):
                unmoved = exc.head
        else:
            return drain_finish.finish(ctx, anchor, branch, view), None
        attempt += 1
    return None, failure


def defer(ctx, tickets, exc):
    """The `DEFERRED` result of a PR whose seam deferred it: the PR, its
    worker and its claims are left as they are, and its one `deferred:` note
    is posted or brought up to date. A note that cannot be posted is said in
    the result, never a reason to fail the build."""
    view, note = exc.view, ""
    try:
        ctx.tracker.upsert_comment(
            view["number"],
            drain_seam.DEFERRED_NOTE,
            f"{drain_seam.DEFERRED_NOTE} {exc.line}",
        )
    except tracker_core.TrackerError as err:
        note = f"note not posted: {one_line(err, 150)}"
    return {
        "tickets": tickets,
        "via": view["url"],
        "line": exc.line,
        "note": note,
        "pr": view["number"],
        "outcome": drain_finish.DEFERRED,
    }


def hand_to_chris(ctx, anchor, reason, kind, tries=(), bundle=None):
    """Hand `bundle` (default: `bundle_of` the anchor) to Chris. A landing passes the PR's own
    tickets: none of them is claimed, so `bundle_of` would name the anchor alone."""
    branch, landed = drain_claims.branch_of(anchor, kind), bundle is not None
    bundle = bundle or drain_claims.bundle_of(ctx, anchor)
    worker = (
        "its worker is a subagent of the repo's host session's, which stays up: "
        "check it by hand"
        if not landed
        else "no worker ran: drain only checked and tried to merge its open PR"
    )
    kept = drain_claims.kept_workspace(ctx, anchor, kind)
    kept = Path(kept).name if kept and not kept.startswith("(") else branch
    for n in bundle:
        drain_shell.relabel(
            ctx, n, drain_config.HUMAN, also_remove=[drain_config.READY]
        )  # one state label, not two
        drain_shell.asked(
            ctx.tracker.comment,
            n,
            drain_config.status(
                f"{drain_config.HANDED_NOTE} this ticket (bundle {drain_shell.refs(bundle)}). "
                f"Last failure: {reason} The worktree {kept} is kept for inspection and {worker}; "
                "drain skips this ticket until that worktree is removed."
                + drain_tries.section(tries)
            ),
        )
    return bundle


Result = collections.namedtuple(
    "Result",
    "merged closed handed deferred stop ended passed unread specs",
    defaults=({},),
)


def survey(ctx, retry=True):
    """`(queue, waiting, stranded, candidates, passed, behind)`: one read of the queue.
    `candidates` is the queue's tickets that may anchor a bundle; `passed`
    also names the queued ones whose workspace is kept; `behind` is `read_queue`'s."""
    queue, waiting, stranded, passed, behind = drain_queue.read_frontier(ctx, retry)
    candidates = drain_claims.anchors(ctx, queue)
    kept = sorted({t[0] for t in queue} - {t[0] for t in candidates})
    return (
        queue,
        waiting,
        stranded,
        candidates,
        passed + [(n, "workspace kept") for n in kept],
        behind,
    )


def say_unresolved(ctx, prog, passed):
    """Once per drain, before its first bundle: one `unresolved at start:` line per ready
    ticket `passed` holds as unresolved, with the same reason its `passed over:` line gives."""
    if prog.preflight:
        return
    prog.preflight = True
    for n, why in passed:
        if why.startswith(drain_queue.UNRESOLVED):
            drain_shell.say(f"unresolved at start: #{n} {title_of(ctx, n)}  {why}")


def preflight_for_resume(ctx, prog):
    """A resumed bundle starts before any queue read, so the preflight reads the queue
    itself first. A failed read is said, never taken for an empty list."""
    if prog.preflight:
        return
    try:
        queue, waiting, _, passed, _ = drain_queue.read_frontier(ctx, retry=False)
    except drain_errors.DrainError as exc:
        prog.preflight = True
        drain_shell.say(f"unresolved at start: not read ({one_line(exc, 150)})")
        return
    prog.seen = (
        queue,
        waiting,
        passed,
    )  # a stop during this bundle still names what was read
    say_unresolved(ctx, prog, passed)


def say_waiting(waiting):
    for spec in waiting:
        drain_shell.say(
            f"waiting: ready slices of spec #{spec}, which drain cannot start (it is not "
            "ready-for-agent, is claimed, or is blocked)"
        )
