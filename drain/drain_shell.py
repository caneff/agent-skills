"""`drain`'s git, tracker and process calls and its progress line. See `drain/CONTRACT.md`."""

import ctypes
import resource
import signal
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_errors
import scratch_run
import shellcmd
import tracker_core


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
    """The label names of a REST or `gh issue view` issue."""
    try:
        return tracker_core.labels(issue)
    except tracker_core.TrackerError as exc:
        raise drain_errors.DrainError(str(exc)) from exc


def asked(call, *args):
    """`call(*args)`, a call on `ctx.tracker`; a tracker that cannot answer is a `DrainError`."""
    try:
        return call(*args)
    except tracker_core.TrackerError as exc:
        raise drain_errors.DrainError(str(exc)) from None


def issue_view(ctx, n, fields):
    """`gh issue view`'s object for ticket `n` with the comma-separated `fields`."""
    return asked(ctx.tracker.issue_view, n, fields)


def pr_head(ctx, branch):
    return asked(ctx.tracker.pr_view, branch, "headRefOid")["headRefOid"]


def open_pr(ctx, branch):
    prs = asked(ctx.tracker.open_prs, branch)
    return prs[0] if prs else None


def ready_pr(ctx, branch):
    """The open PR of `branch` unless it is a draft: a worker that ends with only a draft
    (its seam run red, or cut short) has not put a PR up (#3329)."""
    pr = open_pr(ctx, branch)
    return None if pr and pr.get("isDraft") else pr


def relabel(ctx, n, add, also_remove=()):
    """Move ticket `n` from in-progress to `add`, dropping drain's assignment and `also_remove`."""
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


def utc_in(seconds):
    """The UTC time `seconds` from now, as `2026-12-15T10:00:00Z`: a deadline
    in a progress line is absolute, so a reader needs no clock of its own."""
    when = datetime.fromtimestamp(time.time() + seconds, UTC)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def say_where(kind, what, branch, limit=None, seconds=None):
    """Say `<kind>: <what> <branch>`, then `  until <UTC> (<limit>)` when a deadline applies
    (`drain/CONTRACT.md` § Progress lines)."""
    until = "" if limit is None else f"  until {utc_in(seconds)} ({limit})"
    say(f"{kind}: {what} {branch}{until}")
