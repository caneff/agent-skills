"""`drain`'s git, tracker and process calls, and its progress line. The contract:
`drain/CONTRACT.md`.
"""

import ctypes
import resource
import signal
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_errors
import scratch_run
import shellcmd
import tracker


def refs(tickets):
    """`#1 #2`: tickets as they are written in a line of output."""
    return " ".join(f"#{n}" for n in tickets)


def git(args, cwd, ok=(0,)):
    """`git <args>` in `cwd`: its stripped stdout; an exit outside `ok` is a `DrainError`."""
    try:
        return shellcmd.git(args, cwd=cwd, ok=ok).stdout.strip()
    except shellcmd.CmdError as exc:
        raise drain_errors.DrainError(str(exc)) from None


def labels_of(issue):
    """The label names of a REST or `gh issue view` issue, the one parser (`tracker.labels`)."""
    try:
        return tracker.labels(issue)
    except tracker.TrackerError as exc:
        raise drain_errors.DrainError(str(exc)) from exc


def asked(call, *args):
    """`call(*args)`, a call on `ctx.tracker`; a tracker that cannot answer is a `DrainError`."""
    try:
        return call(*args)
    except tracker.TrackerError as exc:
        raise drain_errors.DrainError(str(exc)) from None


def issue_view(ctx, n, fields):
    """`gh issue view`'s object for ticket `n` with the comma-separated `fields`."""
    return asked(ctx.tracker.issue_view, n, fields)


def relabel(ctx, n, add, also_remove=()):
    """Move ticket `n` from in-progress to `add` and drop drain's assignment;
    `also_remove` names labels to drop beside in-progress."""
    asked(ctx.tracker.relabel, n, [add], [drain_config.CLAIMED, *also_remove], "@me")


def run_group(cmd, cwd, timeout, preexec=None):
    """`scratch_run.run_group`'s `(exit code, output)`; its wall clock is a `DrainError`."""
    try:
        return scratch_run.run_group(cmd, cwd, timeout, preexec=preexec)
    except scratch_run.ScratchError as exc:
        raise drain_errors.DrainError(str(exc)) from None


def _cap_session():
    resource.setrlimit(
        resource.RLIMIT_AS,
        (drain_config.MEMORY_CAP_BYTES, drain_config.MEMORY_CAP_BYTES),
    )
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG: die with drain


def origin_slug(root):
    """`owner/name` of `root`'s origin; a remote that is not github.com is a `DrainError`."""
    try:
        slug = shellcmd.origin_slug(root)
    except shellcmd.CmdError as exc:
        raise drain_errors.DrainError(str(exc)) from None
    if slug is None:
        raise drain_errors.DrainError(f"origin of {root} is not a github.com repo")
    return slug


def say(text):
    """One progress line, flushed: `job-run` copies drain's stdout into the run's
    progress file, and a buffered line would reach it only at exit."""
    print(text, flush=True)
