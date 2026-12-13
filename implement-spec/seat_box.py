"""Whether this session holds a controller's seat, and what a declared
parallel job takes out of its free slots. Also the loop's `git` runner and
default-branch reader. Why each rule reads the way it does:
`references/loop.md`.
"""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import shellcmd
from holds import LoopError, key_of


def origin_default(repo="."):
    """`origin/<default>`, as the checkout at `repo` records it — never
    assumed to be `main`."""
    try:
        return shellcmd.default_branch(repo)
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None


INTEGRATION_BRANCH = re.compile(r"spec-[0-9]+")


def git(args, cwd=None, timeout=None):
    """`git` with the arguments given, from `cwd` (the cwd the controller is in
    by default) — the seat check's runner and, with a workspace, the diff's.
    Its stdout; a failure is a `LoopError`."""
    try:
        return shellcmd.git(args, cwd=cwd, timeout=timeout or shellcmd.TIMEOUT).stdout
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None


def seat(run, default=origin_default):
    """The branch the controller is sitting on, or a refusal saying why this
    seat is not a controller's.

    `run(args) -> stdout` is `git` with the arguments given; `default()` reads
    `origin/<default>`. Three refusals:
    a linked worktree, a detached HEAD, and any branch other than this
    checkout's default. One linked worktree is accepted, and the answer says
    so: a `spec-<n>` branch (#1312). Why each, why that one, and why the
    checkout need not hold the target repo: `references/loop.md`.
    """
    git_dir = os.path.realpath(run(["rev-parse", "--absolute-git-dir"]).strip())
    common = run(["rev-parse", "--git-common-dir"]).strip()
    # `--git-common-dir` answers relative to the cwd in an older git, so it is
    # resolved rather than compared as text.
    common = os.path.realpath(common)
    branch = run(["branch", "--show-current"]).strip()
    if git_dir != common:
        if INTEGRATION_BRANCH.fullmatch(branch):
            return f"{branch} (a spec run's linked worktree: a controller's seat)"
        raise LoopError(
            f"this is a linked worktree ({git_dir}) — inside one, /implement "
            "reads the session as a worker, not a controller. Run the loop "
            "from a primary checkout's default branch."
        )
    if not branch:
        raise LoopError(
            "detached HEAD — neither a controller's seat nor a worker's. "
            "Check out the default branch."
        )
    default = default()
    default = default.split("/", 1)[1] if "/" in default else default
    if branch != default:
        raise LoopError(
            f"on {branch}, not this checkout's default branch ({default}) — "
            "a controller runs from the default branch."
        )
    return branch


def job_cores(key, record):
    """A live clump's outstanding parallel job, as cores to charge.

    `None` is not zero. A worker nobody recorded and a worker that declared it
    launched nothing read alike from here, and charging the first as the
    second is a dispatch into a box already at 25.8 load — so the absent
    record is refused by name, one layer under the skill's own rule that
    silence is not zero.
    """
    if record is None:
        raise LoopError(
            f"#{key} is live with no job record — record what that worker has "
            "out with `runfile.py job` (its cores, or --none) before "
            "dispatching, because silence is not zero"
        )
    if not isinstance(record, dict):
        raise LoopError(f"#{key}: not a job record: {record!r}")
    state, cores = record.get("state"), record.get("cores", 0)
    if state not in ("running", "none", "done"):
        raise LoopError(f"#{key}: not a job state: {state!r}")
    if isinstance(cores, bool) or not isinstance(cores, int) or cores < 0:
        raise LoopError(f"#{key}: not a core count: {cores!r}")
    if state != "running":
        return 0
    if cores < 1:
        raise LoopError(f"#{key}: a running job names at least one core")
    return cores


def core_room(free, in_flight):
    """The free slots a run really has, once every outstanding parallel job's
    declared cores are charged against them.

    A slot is one core's worth of machine until a worker says otherwise, so a
    worker that declares an 8-core job is holding eight slots' worth and the
    seven past its own come off the free ones. That is the bridge the trial
    had nothing for: the controller's budget was in slots, the contention was
    in cores, and a run with a free slot dispatched into a box already at
    25.8 load.

    Each declaration is read off the **clump's own** `job` record, which the
    run file holds, so it survives the restart that a declaration living in
    one dispatch's argv would not.
    """
    held = []
    charged = 0
    for clump in sorted(in_flight, key=key_of):
        key = key_of(clump)
        cores = job_cores(key, clump.get("job"))
        if cores > 1:
            charged += cores - 1
            held.append((key, cores))
    return {"room": max(0, free - charged), "held": held, "charged": charged}


def render_cores(state, free):
    """The declared jobs as a controller's status line carries them, or
    nothing to say when no worker declared one."""
    if not state["held"]:
        return ""
    jobs = ", ".join(f"#{key} declared {cores} cores" for key, cores in state["held"])
    return (
        f"cores: {jobs} — {state['charged']} of {free} free "
        f"{'slot' if free == 1 else 'slots'} held, room for "
        f"{state['room']}"
    )
