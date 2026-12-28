"""The wait on a worker: host session, shell and job liveness. The contract: `drain/CONTRACT.md`."""

import collections
import dataclasses
import functools
import os
import sys
import time
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_host
import drain_proc
import drain_shell
import drain_spec
import job_runs
import runfile
from scratch_run import one_line

# In the words of `implement/references/controller-variants.md`: drain merges a PR
# unattended, so a step the ticket asks for and the worker cannot do must mean no PR.
NO_PR_STEP = (
    "When a step the ticket asks for was denied, needs Chris's go-ahead or cannot run now, "
    "put no PR up: commit what you have, say in one line what blocks it, and go idle."
)
FINISH = {
    drain_config.TICKET: "Finish /implement for your tickets now: the build, § Review and the PR "
    "(light tier: land the change)",
    drain_config.SPEC: f"Finish this spec now, by `{drain_spec.FINISH_BRIEF}`: the closing "
    "check, the spec-level review, the fix round and the integration PR",
}


def prompt_agent(ctx, agent, text):
    """Send `text` to `agent` through herdr and wait for it to start working or block."""
    if drain_dispatch.agent_status(agent) is None:
        raise drain_errors.WorkerGone(f"the worker {agent} is gone; nothing to prompt")
    drain_dispatch.prompt(ctx, agent, text)


def resume(ctx, agent, kind=drain_config.TICKET):
    """Prompt an idle worker once to continue or say what blocks it, and say so."""
    missing = "integration PR" if kind == drain_config.SPEC else "PR"
    text = (
        f"Unattended drain, no controller: you are idle with no {missing}. "
        f"{FINISH[kind]}. {NO_PR_STEP} Send no messages."
    )
    prompt_agent(
        ctx, agent, drain_dispatch.via_host(text, drain_config.backend_of(ctx))
    )
    drain_shell.say(
        f"resumed: {agent} was idle with no {missing}; sent it one prompt and "
        "restarted the idle grace"
    )


@functools.cache
def say_unowned(line):
    """Name a broken file of no known owner once, not once a look."""
    drain_shell.say(f"run file of unknown owner, not read: {one_line(line, 200)}")


def subagent_trees(ctx):
    """`({ticket: [worktree]}, unread)`: the worktrees of the unsettled subagent clumps in every
    run file targeting this checkout, and why the first unreadable run file of this checkout
    could not be read, else `None`. A broken file whose owner cannot be told is only said.
    What counts as a run file, and whose, is the run file module's."""
    try:
        workers, unreadable, unowned = runfile.session_workers(
            os.path.realpath(ctx.root), slug=ctx.repo.replace("/", "__")
        )
    except runfile.RunFileError as exc:
        raise drain_errors.DrainError(str(exc)) from None
    for line in unowned:
        say_unowned(line)
    trees = {}
    for _, entry in workers:
        for n in entry["tickets"]:
            trees.setdefault(n, []).append(entry["workspace"])
    return trees, one_line(unreadable[0], 150) if unreadable else None


def live_work(workspace, subagent=False):
    return live_job(workspace) is not None or drain_proc.live_shell(
        workspace, own_cwd=subagent
    )


def live_job(workspace):
    """The name of a live `job-run` job whose wrapper runs in or below `workspace`, else `None`:
    a worker that ended its turn to wait on one is idle with no PR, not a failed build.
    `job-run` records no directory, so the wrapper's pid is asked for its cwd."""
    try:
        return job_runs.live_job(workspace, drain_config.JOBS_DIR)
    except OSError as exc:  # one that cannot be read is a failed look, never "no job"
        raise drain_errors.DrainError(
            f"the jobs directory {drain_config.JOBS_DIR} cannot be read: {exc}"
        ) from None


def host_status(ctx, agent, bundle):
    """A bundle's worker is a subagent of the host session, so its state is the run file's and
    its worktree's, never a pane's: `working` while a subagent clump of the bundle has live
    work (`live_work`), else the host's own herdr status, `None` when it is gone. An unreadable
    run file of this checkout is a `DrainError`, never no live work."""
    trees, unread = subagent_trees(ctx)
    if any(live_work(t, subagent=True) for n in bundle for t in trees.get(n, ())):
        return "working"
    if unread:
        raise drain_errors.DrainError(f"a run file cannot be read: {unread}")
    return drain_dispatch.agent_status(agent)


@dataclasses.dataclass
class Wait:
    """One bundle's wait state, shared by all its waits: what drain did for the worker
    (`resumed`, `restarted`: each once per bundle), the PR head a conflict's or a red seam's
    fix started from (`unmoved`) and, in `also`, the hand-over comment's lines for the try
    under way, each written by the step that acts."""

    resumed: bool = False
    restarted: bool = False
    unmoved: str | None = None
    also: list = dataclasses.field(default_factory=list)


# One look at a worker: its status (`None` when the host session is gone), the wait's
# outcome (`"pr"`, `"closed"` or `None`), whether an idle one still has live work, whether
# its host is to be started again, and whether its PR still waits for a push.
Look = collections.namedtuple(
    "Look", "status outcome busy lost unpushed", defaults=(None, False, False, False)
)


def look(ctx, branch, agent, bundle, wait):
    unmoved = wait.unmoved
    mixed = drain_claims.other_backend_clump(ctx, branch)
    if mixed:
        owner, clump = mixed
        if live_work(clump["workspace"], subagent=True):
            return Look("working")
        if drain_shell.ready_pr(ctx, branch):
            return Look("idle", "pr")
        raise drain_errors.MixedBackend(owner)
    status = host_status(ctx, agent, bundle)
    outcome, busy, lost, unpushed = None, False, False, False
    if status is None or status in drain_config.IDLE:
        if drain_shell.ready_pr(ctx, branch):
            # a worker that is gone pushes nothing
            unpushed = (
                bool(unmoved)
                and status is not None
                and drain_shell.pr_head(ctx, branch) == unmoved
            )
            outcome = None if unpushed else "pr"
        elif all(
            drain_shell.issue_view(ctx, n, "state")["state"].lower() == "closed"
            for n in bundle
        ):
            outcome = "closed"
        elif status is None:
            if wait.restarted:
                raise drain_errors.WorkerGone(
                    f"the worker {agent} is gone and the build has no PR"
                )
            lost = True
    if not outcome and status in drain_config.IDLE:
        busy = live_work(drain_claims.workspace_of(ctx, branch))
    return Look(status, outcome, busy, lost, unpushed)


def wait_for_worker(
    ctx,
    branch,
    agent,
    bundle,
    kind=drain_config.TICKET,
    wait=None,
):
    """`"pr"` once the branch has an open PR and its worker is idle or gone; `"closed"` when it
    went idle with every ticket closed and no PR (the light tier lands on main itself, or a
    ticket was moot). Failed builds: a worker blocked with no PR past the grace, a vanished one
    with neither, the wall clock. A look that errors is tried again; `LOOK_ERRORS` in a row
    end the wait. `kind` is `SPEC` for a spec's finish worker. Live work in an idle worker's
    workspace restarts its idle grace; the wall clock still ends the wait. A host gone with no
    PR is restarted once (`wait.restarted`), and gone again is a failed build. A worker idle past
    the grace with no PR is prompted once (`wait.resumed`) and its grace restarts; idle again past
    it, or blocked, is an `IdleAfterResume`. A bundle's waits share one `wait`, so each happens
    once per bundle, not per wait. `wait.unmoved` is the PR head a conflict's or a red seam's fix
    started from: while the PR still has it an idle host is no sign of done, so the wait goes
    on until a push or the grace."""
    limit = drain_config.WALL_CLOCK_SECONDS
    deadline, stalled_since, errors = time.monotonic() + limit, None, 0
    drain_shell.say_where("step", "build", branch, "wall clock", limit)
    told = None
    wait = Wait() if wait is None else wait
    while True:
        try:
            seen = look(ctx, branch, agent, bundle, wait)
            errors = 0
        except (drain_errors.WorkerGone, drain_errors.MixedBackend):
            raise
        except runfile.RunFileError as exc:
            errors += 1
            if errors >= drain_config.LOOK_ERRORS:
                raise drain_errors.DrainError(
                    f"a run file cannot be read: {one_line(exc, 150)}"
                ) from None
        except (drain_errors.DrainError, drain_errors.DrainStop):
            errors += 1
            if errors >= drain_config.LOOK_ERRORS:
                raise
        else:
            stalled = (
                seen.status in drain_config.IDLE or seen.status in drain_config.STALLED
            ) and not seen.busy
            stalled_since = (stalled_since or time.monotonic()) if stalled else None
            if seen.outcome:
                if seen.outcome == "pr":
                    say_worker(branch, "PR up", told)
                return seen.outcome
            if seen.lost:
                wait.restarted = True
                wait.also.append("restarted its host session")
                drain_host.restart(ctx, min(bundle), kind)
                stalled_since = None
            if seen.status is not None:
                told = say_state(
                    branch,
                    told,
                    seen,
                    stalled_since if stalled else None,
                    deadline,
                    wait.resumed,
                )
            if stalled and (
                time.monotonic() - stalled_since >= drain_config.IDLE_GRACE_SECONDS
            ):
                if seen.unpushed:
                    return "pr"
                stalled_since = None
                grace_over(ctx, agent, kind, seen.status, wait)
        if time.monotonic() > deadline:
            raise drain_errors.DrainError(
                f"the worker {agent} passed the {limit}s wall clock"
            )
        time.sleep(drain_config.POLL_SECONDS)


def say_state(branch, told, seen, stalled_since, deadline, was_resumed):
    if stalled_since is None:
        state, left, then = "working", deadline - time.monotonic(), None
    else:
        state = "blocked" if seen.status in drain_config.STALLED else "idle"
        left = stalled_since + drain_config.IDLE_GRACE_SECONDS
        left -= time.monotonic()
        then = (
            "check again"
            if seen.unpushed
            else "hand over"
            if seen.status in drain_config.STALLED or was_resumed
            else "nudge"
        )
    limit_said = "wall clock" if then is None else f"idle grace, then {then}"
    return say_worker(branch, state, told, left, limit_said)


def grace_over(ctx, agent, kind, status, wait):
    if status in drain_config.IDLE and not wait.resumed:
        wait.resumed = True  # before the prompt: one that failed was still the one
        wait.also.append("prompted it to continue while idle with no PR")
        try:
            resume(ctx, agent, kind)
        except drain_errors.WorkerGone:
            raise
        except drain_errors.DrainError as exc:
            raise drain_errors.IdleAfterResume(
                f"the worker {agent} is {status} with no PR, and drain's one "
                f"resume prompt failed: {one_line(exc, 150)}"
            ) from None
    elif wait.resumed:
        raise drain_errors.IdleAfterResume(
            f"the worker {agent} is {status} with no PR, and drain's one "
            "resume prompt did not help"
        )
    else:  # blocked: a prompt would be typed into a dialog, so hand it over
        raise drain_errors.IdleAfterResume(
            f"the worker {agent} is {status} with no PR past the grace, "
            "waiting on something drain cannot answer"
        )


def say_worker(branch, state, told, seconds=None, limit=None):
    """Say the `worker:` line unless `told`, the (state, limit) said last, is the same; returns
    what was said. A new limit alone is a new line: its deadline is new."""
    said = (state, limit)
    if said != told:
        drain_shell.say_where(
            "worker", state, branch, limit if seconds is not None else None, seconds
        )
    return said
