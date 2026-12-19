"""One bundle's run (resume, nudge, `work`, the hand-off to Chris), and the queue survey
and lines the top loop prints around it. The contract: `drain/CONTRACT.md`.
"""

import collections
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
import drain_host
import drain_merge
import drain_queue
import drain_seam
import drain_session
import drain_shell
import drain_tries
import drain_worker
import frontier
import pr_settle
import runfile
import tracker_core
from scratch_run import one_line


def resume(ctx, agent, spec=None):
    """Prompt an idle worker once to continue or say what blocks it, and say so
    (#1710, #2151). `spec` is the spec number when the worker is a spec run."""
    kind, missing = (
        (drain_config.SPEC, "integration PR") if spec else (drain_config.TICKET, "PR")
    )
    text = (
        f"Unattended drain, no controller: you are idle with no {missing}. "
        f"{FINISH[kind]}. {NO_PR_STEP} Send no messages."
    )
    prompt_agent(
        ctx,
        agent,
        text if spec else drain_dispatch.via_host(text, drain_config.backend_of(ctx)),
    )
    drain_shell.say(
        f"resumed: {agent} was idle with no {missing}; sent it one prompt and "
        "restarted the idle grace"
    )


def resume_slices(ctx, spec, slices):
    """Prompt each idle slice worker with no PR, before its stale spec run is, which is once
    (#2350): a background command it waits on may be hung, or have ended with its notice
    lost, and the spec run cannot tell. A slice whose PR already merged into `spec-<n>` is
    left alone, its ticket staying claimed until the integration PR. A look or a prompt
    that fails is said and costs the spec run nothing."""
    for n in slices:
        agent = drain_dispatch.agent_name(ctx, n, drain_config.TICKET)
        try:
            if drain_dispatch.agent_status(
                agent
            ) not in drain_config.IDLE or drain_worker.open_pr(
                ctx, drain_claims.branch_of(n, drain_config.TICKET)
            ):
                continue
            if n in drain_shell.asked(
                frontier.fetch_landed,
                ctx.tracker,
                drain_claims.branch_of(spec, drain_config.SPEC),
            ):
                continue
            prompt_agent(ctx, agent, SLICE_PROMPT)
        except (drain_errors.DrainError, drain_errors.DrainStop) as exc:
            drain_shell.say(f"not resumed: {agent}: {one_line(exc, 150)}")
            continue
        drain_shell.say(
            f"resumed: {agent} was an idle slice worker with no PR; sent it one prompt"
        )


SLICE_PROMPT = (
    "Unattended drain: you are idle with no PR and your spec run is waiting on you. A "
    "background command you were waiting on may be hung, or have ended without a notice: "
    "read its output, stop it if it is hung, and finish /implement for your ticket, "
    "reporting to your controller as your brief says."
)


# What a worker with no PR yet is told to finish, by anchor kind.
# Said once, after FINISH, in the words of
# `implement/references/controller-variants.md` (#2227): drain merges
# a PR unattended, so a step the ticket asks for and the worker cannot do must mean no PR.
NO_PR_STEP = (
    "When a step the ticket asks for was denied, needs Chris's go-ahead or cannot run now, "
    "put no PR up: commit what you have, say in one line what blocks it, and go idle."
)
FINISH = {
    drain_config.TICKET: "Finish /implement for your tickets now: the build, § Review and the PR "
    "(light tier: land the change)",
    drain_config.SPEC: "Finish /implement-spec for this spec now: the slices, the spec-level review "
    "and the integration PR",
}


def nudge_text(reason, pr_up, kind):
    head = "Unattended drain, no controller: "
    if pr_up:
        return (
            head
            + f"the PR is up but drain's check of it failed: {reason} Fix that, push to the PR branch, "
            "and send no messages."
        )
    finish = FINISH[
        drain_config.SPEC if kind == drain_config.SPEC else drain_config.TICKET
    ]
    return (
        head
        + f"the PR is not up yet ({reason}). {finish}. {NO_PR_STEP} Send no messages."
    )


def nudge(ctx, agent, branch, reason, kind):
    """Prompt the worker with why the first try failed and wait for it to start
    working, so the next look at it is not the idle it was in before the prompt."""
    # a spec run is the pane prompted; a plain bundle's worker is the host session's subagent
    text = nudge_text(reason, bool(drain_worker.open_pr(ctx, branch)), kind)
    prompt_agent(
        ctx,
        agent,
        text
        if kind == drain_config.SPEC
        else drain_dispatch.via_host(text, drain_config.backend_of(ctx)),
    )


def prompt_agent(ctx, agent, text):
    """Send `text` to `agent` through herdr and wait for it to start working or block."""
    if drain_dispatch.agent_status(agent) is None:
        raise drain_errors.WorkerGone(f"the worker {agent} is gone; nothing to prompt")
    drain_dispatch.prompt(ctx, agent, text)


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
            bundle[:], why = drain_dispatch.choose_bundle(ctx, anchor, others, log)
            if why:
                drain_shell.asked(
                    ctx.tracker.comment,
                    anchor,
                    drain_config.status(
                        f"{drain_config.CHOOSER_NOTE} #{anchor} alone: {why}"
                    ),
                )
            drain_shell.asked(
                ctx.tracker.comment,
                anchor,
                drain_config.status(
                    f"{drain_config.BUNDLE_NOTE} {' '.join(str(n) for n in bundle)} {drain_config.count_note(len(others))}"
                ),
            )
        if kind == drain_config.SPEC:
            drain_host.hand_spec(ctx, anchor)
        else:
            drain_dispatch.dispatch(ctx, bundle)
    except (drain_errors.ReadFailed, drain_errors.DrainStop, drain_errors.DrainError):
        drain_claims.withdraw_anchor(ctx, anchor)
        raise


def work(ctx, anchor, others, resumed, started, kind, tries=None):
    """`([result, ...], None)` or `(None, the second failure's one-line reason)`;
    appends the bundle's tickets to `started` once its worker exists.
    Attempt 1 starts the worker (a resumed bundle finds it or its PR already
    there); attempt 2 prompts the same worker with the first failure's reason,
    since its workspace exists and a second dispatch would refuse it. Each
    failed try appends its line to `tries`, for the hand-over comment."""
    branch, agent, reason, bundle = (
        drain_claims.branch_of(anchor, kind),
        drain_dispatch.host_name(ctx),
        "",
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
        return None, f"a run file cannot be read: {one_line(exc, 150)}"
    for attempt in (1, 2):
        did = (
            "prompted with try 1's failure"
            if attempt == 2
            else "resumed the worker already there"
            if resumed
            else "started the worker"
        )
        since = drain_tries.head(ctx, branch)
        prompted, reran, started_again = (
            len(resumed_agents),
            len(drain_merge.RERAN_HEADS),
            len(restarted),
        )
        try:
            if attempt == 2:
                nudge(ctx, agent, branch, reason, kind)
            elif not resumed:
                _start_bundle(ctx, anchor, branch, others, kind, bundle)
            elif (
                kind == drain_config.SPEC
                and attempt == 1
                and Path(drain_claims.workspace_of(ctx, branch)).is_dir()
                and drain_worker.unhosted_spec(ctx, anchor, agent, branch)
            ):
                # a stopped drain kept this run's workspace and nothing runs in it (#2131)
                drain_shell.say(
                    f"resuming: #{anchor} spec run restarted in its kept workspace"
                )
                drain_host.hand_spec(ctx, anchor, resume=True)
            tickets = [anchor] + (
                sorted(drain_claims.noted(ctx, anchor))
                if kind == drain_config.TICKET
                else []
            )
            if attempt == 1:
                announce(ctx, anchor, tickets)
                started[:] = tickets
            if (
                drain_worker.wait_for_worker(
                    ctx,
                    branch,
                    agent,
                    tickets,
                    spec=anchor if kind == drain_config.SPEC else None,
                    resumed=resumed_agents,
                    restarted=restarted,
                )
                == "closed"
            ):
                if (
                    kind == drain_config.SPEC
                ):  # a slice its run released is open, and is no part of the record
                    tickets[:] = [
                        n
                        for n in tickets
                        if drain_shell.issue_view(ctx, n, "state")["state"].lower()
                        == "closed"
                    ]
                return drain_finish.finish_closed(ctx, branch, tickets), None
            view = drain_merge.verify_pr(ctx, branch, anchor, kind)
            view["before"] = drain_finish.main_sha(
                ctx
            )  # `{before}` of the deploy (#1726), read as the seam's check last left it
            drain_shell.say_where("step", "merge", branch)
            try:
                pr_settle.merge(
                    pr_settle.gh_reader(view["number"], ctx.repo, tracker=ctx.tracker),
                    pr_settle.gh_merger(view["number"], ctx.repo, tracker=ctx.tracker),
                    view["headRefOid"],
                    ci=lambda: pr_settle.runs_on_pull_request(ctx.tracker),
                    advisory=lambda base: pr_settle.advisory_checks(ctx.tracker, base),
                    comment=lambda body, n=view["number"]: ctx.tracker.comment(n, body),
                    merged_prs=ctx.tracker.merged_prs,
                )
            except pr_settle.OneWayError as exc:
                raise drain_errors.DoorHold(
                    f"{view['url']} {exc}. {chris_lines(ctx, branch, view)}"
                ) from exc
            except pr_settle.SettleError as exc:
                raise drain_errors.DrainError(f"{view['url']} {exc}") from exc
        except drain_errors.Deferred as exc:
            return [defer(ctx, tickets, exc)], None
        except drain_errors.Waiting as exc:
            return [
                {
                    "tickets": [anchor],
                    "blockers": exc.blockers,
                    "outcome": drain_finish.WAITING,
                }
            ], None
        except drain_errors.DrainError as exc:
            reason = one_line(
                exc,
                drain_config.VISUAL_REASON_CHARS
                if isinstance(
                    exc,
                    (
                        drain_errors.VisualHold,
                        drain_errors.DoorHold,
                        drain_errors.SeamRed,
                    ),
                )
                else drain_config.REASON_CHARS,
            )
            if isinstance(exc, drain_errors.SeamRed):
                reason = drain_errors.SeamReason(reason, exc)
            also = []
            if len(resumed_agents) > prompted:
                also.append("prompted it to continue while idle with no PR")
            if len(restarted) > started_again:
                also.append("restarted its host session")
            if len(drain_merge.RERAN_HEADS) > reran:
                also.append("re-ran its failed checks")
            tries.append(
                drain_tries.line(
                    attempt,
                    did,
                    drain_tries.commits(ctx, branch, since),
                    also,
                    one_line(reason, drain_config.REASON_CHARS),
                )
            )
            if not started:  # a failure before the announce (a dispatch that failed after the claim): the bundle was still worked
                announce(ctx, anchor, bundle)
                started[:] = bundle
            # no second try for an `IdleAfterResume` (the resume was one, or the worker is
            # blocked on a dialog), a `Hold`, or a mixed-backend PR (never cross-backend nudge)
            if mixed or isinstance(
                exc, (drain_errors.IdleAfterResume, drain_errors.Hold)
            ):
                return None, drain_errors.DoorReason(reason) if isinstance(
                    exc, drain_errors.DoorHold
                ) else reason
        else:
            return drain_finish.finish(ctx, anchor, branch, view, kind), None
    return None, reason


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


def hand_to_chris(ctx, anchor, reason, kind, tries=()):
    branch = drain_claims.branch_of(anchor, kind)
    # the worker, or the spec run, is the host session's: no pane of its own to close
    closed = []
    unread = ""
    try:
        bundle = drain_claims.bundle_of(ctx, anchor, kind)
    except (
        drain_errors.DrainError
    ) as exc:  # a slice that cannot be placed is said, never dropped (#2302)
        if kind != drain_config.SPEC:
            raise
        bundle = [anchor]
        unread = (
            f" Its claimed tickets could not be read ({one_line(exc, 150)}): "
            "any still in-progress were not handed over, so check them by hand."
        )
    if (
        kind == drain_config.SPEC
    ):  # the spec run's slice workers would otherwise keep working with nobody to merge them
        closed.extend(
            drain_dispatch.stop_worker(
                drain_dispatch.agent_name(ctx, n, drain_config.TICKET)
            )
            for n in bundle[1:]
        )
    pane = (
        (
            "its worker's pane is closed"
            if all(closed)
            else "herdr could not close its worker's pane, so the worker may still be running: "
            "check it by hand"
        )
        if closed
        else "its worker is "
        + ("the" if kind == drain_config.SPEC else "a subagent of the")
        + " repo's host session's, which stays up: check it by hand"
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
                f"Last failure: {reason} The worktree {kept} is kept for inspection and {pane}; "
                "drain skips this ticket until that worktree is removed."
                + unread
                + drain_tries.section(tries)
            ),
        )
    return bundle


Result = collections.namedtuple(
    "Result", "merged closed handed deferred stop ended passed unread waiting"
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
