"""The wait on a worker: pane, shell and job liveness. The contract: `drain/CONTRACT.md`."""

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
import drain_queue
import drain_shell
import drain_work
import frontier
import runfile
import tracker_core
from scratch_run import one_line


def spec_waiting_on(ctx, spec):
    """The open tickets that block `spec`'s remaining slices, `[]` when the spec is not waiting
    on any (#2317). Waiting needs every open slice of the spec to be a blocked one whose
    blockers can be named, so these are no wait: a ready slice, an unresolved one, a blocked one
    with no nameable blocker, a `ready-for-human` or `needs-info` slice (it needs Chris, not a
    blocker), or a read that fails. A spec is never held back on a guess. The frontier is the
    reader, as at pick time (`barren_specs`)."""
    try:
        listing = drain_shell.asked(ctx.tracker.issues, drain_config.READY)
        issues = {i["number"]: i for i in listing}
        buckets = frontier.frontier(
            ctx.repo,
            drain_config.READY,
            tracker=drain_queue.Listed(ctx.tracker, listing),
        )
        if any(
            t["spec"] == spec for t in buckets["slice"]
        ) or drain_queue.human_held_specs(ctx, {spec}):
            return []
        blockers = set()
        for name in ("blocked", "upstream", "unresolved"):
            for t in buckets[name]:
                try:
                    if drain_claims.parent_number(ctx, issues[t["number"]]) != spec:
                        continue
                except drain_errors.MalformedParentError:
                    continue
                named = (
                    t["blockers"]
                    or drain_queue.native_blockers(ctx, issues[t["number"]])
                    if name != "unresolved"
                    else ()
                )
                if not named:
                    return []
                # a blocker in another repo is no ticket here to wait on (nor an int to sort)
                blockers.update(
                    b for b in named if not tracker_core.is_foreign_blocker(b)
                )
        return sorted(blockers)
    except (drain_errors.DrainError, tracker_core.TrackerError):
        return []


def slices_working(ctx, spec):
    """Whether any slice worker of `spec` is `working`, or idle beside live work in its
    workspace (`live_work`, #2227, #2350): the spec run's pane sits idle while it waits
    on them, which is no failed build. A subagent slice has no pane: it is working when
    there is live work in its worktree, which the run file names."""
    trees, settled, unread = subagent_trees(ctx)
    for n in drain_claims.claimed_slices(ctx, spec):
        if any(live_work(tree, subagent=True) for tree in trees.get(n, ())):
            return True
        status = drain_dispatch.agent_status(
            drain_dispatch.agent_name(ctx, n, drain_config.TICKET)
        )
        # A slice with neither a pane nor a subagent worktree may be the subagent of
        # a run file that could not be read: a failed look, never "not working".
        if status is None and n not in trees and n not in settled and unread:
            raise drain_errors.DrainError(f"a run file cannot be read: {unread}")
        if status is None or status in drain_config.STALLED:
            continue
        if status not in drain_config.IDLE:
            return True
        if live_work(drain_claims.workspace_path(ctx, n, drain_config.TICKET)):
            return True
    return False


def subagent_trees(ctx):
    """`({ticket: [worktree]}, settled, unread)`: the worktrees of the unsettled subagent
    clumps in every run file whose target is this checkout, the tickets of the ones that
    landed or closed (a landed slice stays claimed until the integration PR, and has no
    pane), and why the first run file that could not be read could not, else `None`. A run
    file is a `.json` with its `.lock` beside it, which leaves out the candidates and
    in-flight files a controller keeps there."""
    cache = Path(runfile.cache_root(runfile.env_root()))
    here = os.path.realpath(ctx.root)
    trees, settled, unread = {}, set(), None
    try:
        names = sorted(p.name for p in cache.iterdir())
    except FileNotFoundError:  # no run has started
        return trees, settled, unread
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
            if entry["kind"] != runfile.SUBAGENT:
                continue
            if runfile.settled(entry):
                settled.update(entry["tickets"])
                continue
            for n in entry["tickets"]:
                trees.setdefault(n, []).append(entry["workspace"])
    return trees, settled, unread


def live_work(workspace, subagent=False):
    """Whether a `job-run` job or a young background shell is alive in `workspace`, a
    subagent's worktree when `subagent`."""
    return live_job(workspace) is not None or live_shell(workspace, own_cwd=subagent)


def inside(path, root):
    return path == root or path.startswith(root + os.sep)


def live_shell(workspace, own_cwd=False):
    """Whether a Bash tool shell, at most `BACKGROUND_SHELL_SECONDS` old, has a session
    running in `workspace` (or below it) (#2350). A worker that ended its turn to
    wait on a `run_in_background` call, or on a call the harness moved to the background at
    its timeout, sits idle with no `job-run` record. The shell is the one carrying
    `SHELL_MARKER` whose parent does not: a subshell it forked carries it too, and a young
    one must not keep a hung shell alive. The parent is the session, so its directory is
    asked, not the shell's, which may have `cd`ed elsewhere. A subagent's session is the
    controller's own process, which sits outside the subagent's worktree, so `own_cwd` asks
    the shell's directory as well."""
    root = os.path.realpath(workspace)
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        pids = [p.name for p in Path("/proc").iterdir() if p.name.isdigit()]
    except OSError as exc:  # a failed look, never "no shell"
        raise drain_errors.DrainError(f"/proc cannot be read: {exc}") from None
    ticks = os.sysconf("SC_CLK_TCK")
    for pid in pids:
        try:
            if (
                drain_config.SHELL_MARKER
                not in Path(f"/proc/{pid}/cmdline").read_bytes()
            ):
                continue
            # The fields after the parenthesised name: ppid is the 2nd, start time the 20th.
            stat = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
            parent = stat[1]
            if (
                drain_config.SHELL_MARKER
                in Path(f"/proc/{parent}/cmdline").read_bytes()
            ):
                continue
            cwds = [os.path.realpath(Path(f"/proc/{parent}/cwd").readlink())]
            if own_cwd:
                cwds.append(os.path.realpath(Path(f"/proc/{pid}/cwd").readlink()))
        except OSError:  # it ended while we looked, or is not ours to read
            continue
        if (
            any(inside(cwd, root) for cwd in cwds)
            and uptime - int(stat[19]) / ticks <= drain_config.BACKGROUND_SHELL_SECONDS
        ):
            return True
    return False


def live_job(workspace):
    """The name of a `job-run` job still alive whose wrapper runs in `workspace` (or below
    it), else `None`. A worker that started one and ended its turn to wait for it sits idle
    with no PR, which is no failed build (#1715). `job-run` records no directory of its own,
    so the wrapper's pid is asked for its cwd. A run with an `exit` record, no readable pid, a
    dead pid, a pid that is no `job-run` process (a run killed with no `exit` record keeps its
    directory for days, and its pid may be reused) or a cwd we may not read is not live."""
    root = os.path.realpath(workspace)
    try:
        names = sorted(p.name for p in Path(drain_config.JOBS_DIR).iterdir())
    except FileNotFoundError:  # no jobs directory is no job
        return None
    except OSError as exc:  # one that cannot be read is a failed look, never "no job"
        raise drain_errors.DrainError(
            f"the jobs directory {drain_config.JOBS_DIR} cannot be read: {exc}"
        ) from None
    for name in names:
        run = Path(drain_config.JOBS_DIR, name)
        if (run / "exit").exists():
            continue
        try:
            with (run / "pid").open() as f:
                pid = int(f.read().strip())
            with Path(f"/proc/{pid}/cmdline").open("rb") as f:
                if b"job-run" not in f.read():
                    continue
            cwd = os.path.realpath(Path(f"/proc/{pid}/cwd").readlink())
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return name
    return None


def host_status(ctx, agent, bundle):
    """A plain bundle's worker is a subagent of the repo's host session: its state is the run
    file's and its worktree's, never a pane's. `working` while a subagent clump of the bundle
    has live work in its worktree (`live_work`), so a quiet host tab is no failed build; else
    the host session's own herdr status, `None` when it is gone. A run file of this checkout
    that cannot be read is a look that errors (`DrainError`), never no live work: the wait
    tries it again and ends after `LOOK_ERRORS` in a row."""
    trees, _, unread = subagent_trees(ctx)
    if any(live_work(t, subagent=True) for n in bundle for t in trees.get(n, ())):
        return "working"
    if unread:
        raise drain_errors.DrainError(f"a run file cannot be read: {unread}")
    return drain_dispatch.agent_status(agent)


def unhosted_spec(ctx, anchor, agent, branch):
    """Whether a spec parent's kept workspace has no run: its host session is gone or idle, no
    slice of it is working and it has no open PR. A look that fails (herdr, `gh`) stops the
    drain: it is the environment's, and a bundle that cannot be looked at is neither started
    again nor handed to Chris (#2131)."""
    try:
        status = drain_dispatch.agent_status(agent)
        return (
            (status is None or status in drain_config.IDLE)
            and not open_pr(ctx, branch)
            and not slices_working(ctx, anchor)
        )
    except drain_errors.DrainError as exc:
        raise drain_errors.DrainStop(str(exc)) from exc


def wait_for_worker(
    ctx, branch, agent, bundle, spec=None, resumed=None, restarted=None
):
    """`"pr"` once the branch has an open PR and its worker has gone idle (or is
    gone), `"closed"` when it went idle with every ticket closed and no PR
    (the light tier lands on main itself, or a ticket was closed as moot). A
    worker blocked with no PR past the grace, a vanished one with
    neither, and the wall clock are failed builds. A look that errors (`gh`,
    herdr) is tried again; `LOOK_ERRORS` in a row end the wait. `spec` is the spec number when the worker is a spec run:
    its wall clock is `SPEC_WALL_CLOCK_SECONDS`, and a slice worker at work
    restarts its idle grace, as does live work in the workspace of an
    idle worker (`live_work`): the wall clock still ends the wait. A
    host session that is gone with no PR is started again once (`drain_host.restart`,
    `restarted`, shared like `resumed`) and the wait goes on, gone again is a failed build. A
    worker idle past the grace with no PR is prompted once (`resume`, a spec run's idle
    slice workers first, `resume_slices`) and its grace restarts; idle again past it, or blocked, is an `IdleAfterResume`
    (#1710, #2151). `resumed` is the set of agents already resumed, which a
    bundle's waits share so a worker is resumed once, not once per wait. A spec run's
    `bundle` grows in place with the slices it claims (#2302), which `work` reads after the
    wait; `"closed"` means the spec is closed and no slice is still claimed."""
    limit = (
        drain_config.SPEC_WALL_CLOCK_SECONDS
        if spec
        else drain_config.WALL_CLOCK_SECONDS
    )
    deadline, stalled_since, errors = time.monotonic() + limit, None, 0
    drain_shell.say_where("step", "build", branch, "wall clock", limit)
    told = None  # the last (state, limit) said: an unchanged look writes nothing
    resumed = (
        set() if resumed is None else resumed
    )  # the agents resumed so far, shared by a bundle's waits
    restarted = set() if restarted is None else restarted
    while True:
        try:
            held = []
            if (
                spec
            ):  # the slices its run claims join the bundle (recorded when it closes)
                held = drain_claims.claimed_slices(ctx, spec)
                bundle += [n for n in held if n not in bundle]
            status = (
                drain_dispatch.agent_status(agent)
                if spec
                else host_status(ctx, agent, bundle)
            )
            outcome, busy, lost = None, False, False
            if status is None or status in drain_config.IDLE:
                if open_pr(ctx, branch):
                    outcome = "pr"
                elif (
                    all(
                        drain_shell.issue_view(ctx, n, "state")["state"].lower()
                        == "closed"
                        for n in (bundle[:1] if spec else bundle)
                    )
                    and not held
                ):
                    outcome = "closed"
                elif status is None:
                    # a spec run with no kept workspace has nothing to reopen
                    if agent in restarted or (
                        spec
                        and not Path(drain_claims.workspace_of(ctx, branch)).is_dir()
                    ):
                        raise drain_errors.WorkerGone(
                            f"the worker {agent} is gone and the build has no PR"
                        )
                    lost = True
            if (
                not outcome
                and status is not None
                and (status in drain_config.IDLE or status in drain_config.STALLED)
            ):
                if spec:
                    busy = slices_working(ctx, spec)
                if status in drain_config.IDLE and not busy:
                    busy = live_work(drain_claims.workspace_of(ctx, branch))
            errors = 0
        except drain_errors.WorkerGone:
            raise
        except (drain_errors.DrainError, drain_errors.DrainStop):
            errors += 1
            if errors >= drain_config.LOOK_ERRORS:
                raise
        else:
            stalled = (
                status in drain_config.IDLE or status in drain_config.STALLED
            ) and not busy
            stalled_since = (stalled_since or time.monotonic()) if stalled else None
            if outcome:
                if outcome == "pr":
                    say_worker(branch, "PR up", told)
                return outcome
            if (
                lost
            ):  # its session may be resumed: start it again and wait on the new one
                restarted.add(agent)
                drain_host.restart(ctx, bundle[0], spec)
                stalled_since = None
            if status is not None:
                if not stalled:
                    state, left, then = "working", deadline - time.monotonic(), None
                else:
                    state = "blocked" if status in drain_config.STALLED else "idle"
                    left = stalled_since + drain_config.IDLE_GRACE_SECONDS
                    left -= time.monotonic()
                    then = (
                        "hand over"
                        if status in drain_config.STALLED or agent in resumed
                        else "nudge"
                    )
                limit_said = (
                    "wall clock" if then is None else f"idle grace, then {then}"
                )
                told = say_worker(branch, state, told, left, limit_said)
            if stalled and (
                time.monotonic() - stalled_since >= drain_config.IDLE_GRACE_SECONDS
            ):
                if spec and status in drain_config.IDLE and not held:
                    blockers = spec_waiting_on(ctx, spec)
                    if blockers:
                        raise drain_errors.Waiting(blockers)
                if status in drain_config.IDLE and agent not in resumed:
                    resumed.add(
                        agent
                    )  # before the prompt: one that failed was still the one
                    stalled_since = None
                    drain_work.resume_slices(ctx, spec, held)
                    try:
                        drain_work.resume(ctx, agent, spec)
                    except drain_errors.WorkerGone:
                        raise
                    except (
                        drain_errors.DrainError
                    ) as exc:  # the one resume was this prompt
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
        if time.monotonic() > deadline:
            raise drain_errors.DrainError(
                f"the worker {agent} passed the {limit}s wall clock"
            )
        time.sleep(drain_config.POLL_SECONDS)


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


def open_pr(ctx, branch):
    prs = drain_shell.asked(ctx.tracker.open_prs, branch)
    return prs[0] if prs else None
