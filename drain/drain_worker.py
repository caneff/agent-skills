"""The wait on a worker: host session, shell and job liveness. The contract: `drain/CONTRACT.md`."""

import collections
import json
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
    drain_config.SPEC: f"Finish this spec now, by `{drain_spec.FINISH_BRIEF}`: the closing "
    "check, the spec-level review, the fix round and the integration PR",
}


def prompt_agent(ctx, agent, text):
    """Send `text` to `agent` through herdr and wait for it to start working or block."""
    if drain_dispatch.agent_status(agent) is None:
        raise drain_errors.WorkerGone(f"the worker {agent} is gone; nothing to prompt")
    drain_dispatch.prompt(ctx, agent, text)


def resume(ctx, agent, kind=drain_config.TICKET):
    """Prompt an idle worker once to continue or say what blocks it, and say so
    (#1710, #2151)."""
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


def subagent_trees(ctx):
    """`({ticket: [worktree]}, unread)`: the worktrees of the unsettled subagent clumps in
    every run file whose target is this checkout, and why the first run file that could not be
    read could not, else `None`. A run file is a `.json` with its `.lock` beside it, which
    leaves out the candidates and in-flight files a controller keeps there."""
    cache = Path(runfile.cache_root(runfile.env_root()))
    here = os.path.realpath(ctx.root)
    trees, unread = {}, None
    try:
        names = sorted(p.name for p in cache.iterdir())
    except FileNotFoundError:  # no run has started
        return trees, unread
    except OSError as exc:
        raise drain_errors.DrainError(
            f"the run files in {cache} cannot be listed: {exc}"
        ) from None
    for name in names:
        if not name.endswith(".json") or f"{name}.lock" not in names:
            continue
        run_id = name.removesuffix(".json")
        try:
            raw = json.loads((cache / name).read_text())
            # A run file from before `repo` names no checkout, so it is not this one's.
            if raw.get("repo") != here:
                continue
            clumps = runfile.load(run_id, str(cache))["clumps"]
        except (OSError, ValueError, AttributeError, runfile.RunFileError) as exc:
            unread = unread or f"{name}: {one_line(exc, 150)}"
            continue
        for entry in clumps:
            if entry["kind"] != runfile.SUBAGENT or runfile.settled(entry):
                continue
            for n in entry["tickets"]:
                trees.setdefault(n, []).append(entry["workspace"])
    return trees, unread


def live_work(workspace, subagent=False):
    """Whether a `job-run` job or a young background shell is alive in `workspace`, a
    subagent's worktree when `subagent`."""
    return live_job(workspace) is not None or drain_proc.live_shell(
        workspace, own_cwd=subagent
    )


def live_job(workspace):
    """The name of a `job-run` job still alive whose wrapper runs in `workspace` (or below
    it), else `None`. A worker that started one and ended its turn to wait for it sits idle
    with no PR, which is no failed build (#1715). `job-run` records no directory of its own,
    so the wrapper's pid is asked for its cwd. A run with an `exit` record, no readable pid, a
    dead pid, a pid that is no `job-run` process (a run killed with no `exit` record keeps its
    directory for days, and its pid may be reused) or a cwd we may not read is not live."""
    try:
        return job_runs.live_job(workspace, drain_config.JOBS_DIR)
    except OSError as exc:  # one that cannot be read is a failed look, never "no job"
        raise drain_errors.DrainError(
            f"the jobs directory {drain_config.JOBS_DIR} cannot be read: {exc}"
        ) from None


def host_status(ctx, agent, bundle):
    """A bundle's worker is a subagent of the repo's host session: its state is the run
    file's and its worktree's, never a pane's. `working` while a subagent clump of the bundle
    has live work in its worktree (`live_work`), so a quiet host tab is no failed build; else
    the host session's own herdr status, `None` when it is gone. A run file of this checkout
    that cannot be read is a look that errors (`DrainError`), never no live work: the wait
    tries it again and ends after `LOOK_ERRORS` in a row."""
    trees, unread = subagent_trees(ctx)
    if any(live_work(t, subagent=True) for n in bundle for t in trees.get(n, ())):
        return "working"
    if unread:
        raise drain_errors.DrainError(f"a run file cannot be read: {unread}")
    return drain_dispatch.agent_status(agent)


# One look at a worker: its status (`None` when the host session is gone), the wait's
# outcome (`"pr"`, `"closed"` or `None`), whether an idle one still has live work, whether
# its host is to be started again, and whether its PR still waits for a push.
Look = collections.namedtuple(
    "Look", "status outcome busy lost unpushed", defaults=(None, False, False, False)
)


def look(ctx, branch, agent, bundle, restarted, unmoved):
    """One `Look` at the worker of `branch`; `wait_for_worker` states the rules. Raises
    `WorkerGone` for a host gone again, `MixedBackend` for another backend's clump with
    neither live work nor an open PR."""
    mixed = drain_claims.other_backend_clump(ctx, branch)
    if mixed:
        owner, clump = mixed
        if live_work(clump["workspace"], subagent=True):
            return Look("working")
        if drain_shell.open_pr(ctx, branch):
            return Look("idle", "pr")
        raise drain_errors.MixedBackend(owner)
    status = host_status(ctx, agent, bundle)
    outcome, busy, lost, unpushed = None, False, False, False
    if status is None or status in drain_config.IDLE:
        if drain_shell.open_pr(ctx, branch):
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
            if agent in restarted:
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
    resumed=None,
    restarted=None,
    unmoved=None,
):
    """`"pr"` once the branch has an open PR and its worker has gone idle (or is
    gone), `"closed"` when it went idle with every ticket closed and no PR
    (the light tier lands on main itself, or a ticket was closed as moot). A
    worker blocked with no PR past the grace, a vanished one with
    neither, and the wall clock are failed builds. A look that errors (`gh`,
    herdr) is tried again; `LOOK_ERRORS` in a row end the wait. `kind` is `SPEC` for a spec's
    finish worker. Live work in the workspace of an idle worker (`live_work`) restarts its idle
    grace: the wall clock still ends the wait. A
    host session that is gone with no PR is started again once (`drain_host.restart`,
    `restarted`, shared like `resumed`) and the wait goes on, gone again is a failed build. A
    worker idle past the grace with no PR is prompted once (`resume`) and its grace restarts; idle again past it, or blocked, is an `IdleAfterResume`
    (#1710, #2151). `resumed` is the set of agents already resumed, which a
    bundle's waits share so a worker is resumed once, not once per wait. `unmoved` is the
    PR head a conflict's or a red seam's fix started from: while the PR still has it, the
    idle host is no sign that its worker is done, so the wait goes on until a push or the
    grace (#3072, #3143)."""
    limit = drain_config.WALL_CLOCK_SECONDS
    deadline, stalled_since, errors = time.monotonic() + limit, None, 0
    drain_shell.say_where("step", "build", branch, "wall clock", limit)
    told = None  # the last (state, limit) said: an unchanged look writes nothing
    resumed = (
        set() if resumed is None else resumed
    )  # the agents resumed so far, shared by a bundle's waits
    restarted = set() if restarted is None else restarted
    while True:
        try:
            seen = look(ctx, branch, agent, bundle, restarted, unmoved)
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
            if (
                seen.lost
            ):  # its session may be resumed: start it again and wait on the new one
                restarted.add(agent)
                drain_host.restart(ctx, min(bundle), kind)
                stalled_since = None
            if seen.status is not None:
                told = say_state(
                    branch,
                    told,
                    seen,
                    stalled_since if stalled else None,
                    deadline,
                    agent in resumed,
                )
            if stalled and (
                time.monotonic() - stalled_since >= drain_config.IDLE_GRACE_SECONDS
            ):
                if seen.unpushed:
                    return "pr"
                stalled_since = None
                grace_over(ctx, agent, kind, seen.status, resumed)
        if time.monotonic() > deadline:
            raise drain_errors.DrainError(
                f"the worker {agent} passed the {limit}s wall clock"
            )
        time.sleep(drain_config.POLL_SECONDS)


def say_state(branch, told, seen, stalled_since, deadline, was_resumed):
    """Say where a worker still waited on stands and the deadline it is under: the wall
    clock while working, else its idle grace from `stalled_since`."""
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


def grace_over(ctx, agent, kind, status, resumed):
    """A worker with no PR is past its idle grace: prompt an idle one not yet in
    `resumed` once, else raise `IdleAfterResume`."""
    if status in drain_config.IDLE and agent not in resumed:
        resumed.add(agent)  # before the prompt: one that failed was still the one
        try:
            resume(ctx, agent, kind)
        except drain_errors.WorkerGone:
            raise
        except drain_errors.DrainError as exc:  # the one resume was this prompt
            raise drain_errors.IdleAfterResume(
                f"the worker {agent} is {status} with no PR, and drain's one "
                f"resume prompt failed: {one_line(exc, 150)}"
            ) from None
    elif agent in resumed:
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
    """The `worker:` progress line for `state`, unless `told` (the state and
    limit said last) is the same; returns what was said. A new limit with the
    same state (an idle worker past its nudge) is a new line, since the
    deadline it states is a new one."""
    said = (state, limit)
    if said != told:
        drain_shell.say_where(
            "worker", state, branch, limit if seconds is not None else None, seconds
        )
    return said
