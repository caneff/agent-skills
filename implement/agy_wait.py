#!/usr/bin/env python3
"""`agy_wait.py <agent> --worktree <path> [--branch <branch>] [--done-file <path>] [--timeout <seconds>]`:
non-polling event-driven wait for an Antigravity (`agy`) pane.

Designed to run under `job-run --name wait-<agent> -- python3 ~/.agents/skills/implement/agy_wait.py ...`.
Blocks on `herdr agent wait <agent> --until idle --until done --until blocked`:
- On `blocked`: prints the pane tail and state, then exits 0 immediately.
- On `idle` or `done` (herdr answers `done` for a turn that ended unwatched, even with a
  background job still running): checks whether a `job-run` job or `agy` command shell (#3019 P2) is live in
  `--worktree`; if so, waits event-driven and, after a bounded transition window for `agy` to
  resume `working`, loops back to `herdr agent wait`. Otherwise exits 0 on `done` (state=done), `--done-file`
  (newer than launch), open PR for `--branch` (`idle_pr` / `idle_no_pr`), or `idle` with pane tail.
"""

import argparse
import contextlib
import json
import math
import os
import selectors
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
import job_runs
import shellcmd
import tracker as issue_tracker
import tracker_core

TAIL_READ_LINES = 30
TAIL_KEEP_LINES = 15
TRANSITION_SECONDS = 5.0
REARM_BACKOFF_SECONDS = 0.5


class WaitError(Exception):
    """A wait step failed or timed out."""


class TimeoutWaitError(WaitError):
    """The `--timeout` deadline expired before the pane finished."""


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Event-driven wait for an Antigravity (agy) pane."
    )
    parser.add_argument("agent", help="herdr agent name or pane_id")
    parser.add_argument("--worktree", required=True, help="worktree path to monitor")
    parser.add_argument("--branch", help="branch name to check for an open PR")
    parser.add_argument(
        "--done-file", help="completion marker file (must be newer than launch)"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="overall timeout in seconds (0 for no limit)",
    )
    args = parser.parse_args(argv)
    if args.timeout is not None and (
        not math.isfinite(args.timeout) or args.timeout < 0
    ):
        parser.error("--timeout must be a finite non-negative number")
    if args.branch is not None and not args.branch.strip():
        parser.error("--branch must be non-empty")
    return args


def remaining_seconds(deadline):
    """Seconds left until `deadline`, or None when unbounded. Raises TimeoutWaitError at <= 0."""
    if deadline is None:
        return None
    rem = deadline - time.monotonic()
    if rem <= 0:
        raise TimeoutWaitError("timed out")
    return rem


def parse_herdr_wait_result(cmd, returncode, stdout, stderr, until):
    """Decode `herdr agent wait` output, raising `TimeoutWaitError` or `WaitError` on failure."""
    body = {}
    for text in (stdout, stderr):
        with contextlib.suppress(ValueError):
            body = json.loads(text)
            break
    if returncode != 0:
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict) and err.get("code") == "timeout":
            raise TimeoutWaitError(err.get("message") or "timed out waiting for agent")
        detail = (
            (err.get("message") if isinstance(err, dict) else None)
            or (stderr or stdout).strip()
            or f"exit {returncode}"
        )
        raise WaitError(f"herdr {' '.join(cmd)}: {detail}")
    result = body.get("result") if isinstance(body, dict) else None
    if not isinstance(result, dict):
        raise WaitError(f"herdr {' '.join(cmd)}: missing result object")
    record = result.get("agent")
    status = (
        record.get("agent_status")
        if isinstance(record, dict)
        else result.get("agent_status")
    )
    if not isinstance(status, str) or status not in until:
        raise WaitError(f"herdr {' '.join(cmd)}: unexpected agent_status {status!r}")
    return status


def herdr_wait_cmd(agent, until, limit_seconds=None):
    cmd = ["agent", "wait", agent]
    for status in until:
        cmd.extend(["--until", status])
    if limit_seconds is not None:
        cmd.extend(["--timeout", str(max(1, int(limit_seconds * 1000)))])
    return cmd


def herdr_wait(agent, until, deadline=None, timeout_cap=None):
    """Run `herdr agent wait <agent> --until ...` and return the observed `agent_status`."""
    rem = remaining_seconds(deadline)
    limit = (
        min(rem, timeout_cap)
        if rem is not None and timeout_cap is not None
        else (rem if rem is not None else timeout_cap)
    )
    cmd = herdr_wait_cmd(agent, until, limit)
    call_timeout = limit + 5 if limit is not None else None
    started = time.monotonic()
    try:
        r = shellcmd.herdr(cmd, ok=None, timeout=call_timeout)
    except shellcmd.CmdError as exc:
        if limit is not None and time.monotonic() - started >= limit:
            raise TimeoutWaitError(str(exc)) from None
        raise WaitError(str(exc)) from None
    return parse_herdr_wait_result(cmd, r.returncode, r.stdout, r.stderr, until)


def read_pane_tail(agent):
    """Last non-blank lines from `herdr agent read <agent>`, or a one-line unread note."""
    try:
        out = shellcmd.herdr(
            ["agent", "read", agent, "--lines", str(TAIL_READ_LINES)], timeout=15
        ).stdout
    except shellcmd.CmdError as exc:
        return [f"(pane tail unread: {exc})"]
    lines = [ln for ln in out.splitlines() if ln.strip()]
    if not lines:
        return ["(no pane output)"]
    return lines[-TAIL_KEEP_LINES:]


def print_result(agent, outcome, details=""):
    """Print pane tail followed by the outcome line (so job-wake's 20-line tail catches both)."""
    print(f"pane tail ({agent}):")
    for line in read_pane_tail(agent):
        print(f"  {line}")
    suffix = f" {details}" if details else ""
    print(f"agy-wait: state={outcome} agent={agent}{suffix}")


def proc_root():
    return Path(os.environ.get("AGY_WAIT_PROC_DIR", "/proc"))


def own_ancestors():
    """PIDs of this process and its ancestors in the real `/proc` tree."""
    ancestors = {os.getpid(), os.getppid()}
    cur = os.getppid()
    real_proc = Path("/proc")
    while cur > 1:
        try:
            parsed = job_runs.read_stat_fields(real_proc / str(cur) / "stat")
        except (OSError, ValueError):
            break
        if parsed is None:
            break
        ppid = parsed[1]
        if ppid <= 0 or ppid in ancestors:
            break
        ancestors.add(ppid)
        cur = ppid
    return ancestors


def live_job(worktree, proc_dir, jobs_dir, ancestors):
    """Name of a live `job-run` job whose wrapper `cwd` is inside `worktree`, else None."""
    try:
        return job_runs.live_job(
            worktree, jobs_dir, proc_dir=proc_dir, exclude_pids=ancestors
        )
    except OSError as exc:
        raise WaitError(f"cannot read jobs directory {jobs_dir}: {exc}") from None


def wait_for_job(job_name, deadline=None):
    """Block on `job-run --wait <job_name>` until the job is no longer alive."""
    rem = remaining_seconds(deadline)
    started = time.monotonic()
    try:
        r = shellcmd.run(["job-run", "--wait", job_name], ok=None, timeout=rem)
    except shellcmd.CmdError as exc:
        if rem is not None and time.monotonic() - started >= rem:
            raise TimeoutWaitError(str(exc)) from None
        raise WaitError(str(exc)) from None
    if r.returncode not in (0, 11, 12):
        detail = (r.stderr or r.stdout).strip() or f"exit {r.returncode}"
        raise WaitError(f"job-run --wait {job_name}: {detail}")


def live_agy_shell(worktree, proc_dir, ancestors):
    """PID of a live `agy` command shell in `worktree` per #3019 P2, else None."""
    try:
        return job_runs.live_agy_shell(worktree, proc_dir, exclude_pids=ancestors)
    except OSError as exc:
        raise WaitError(f"cannot read proc directory {proc_dir}: {exc}") from None


def _close_fd(fd):
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)


def _start_herdr_wait(agent, until, deadline):
    rem = remaining_seconds(deadline)
    cmd = ["herdr", *herdr_wait_cmd(agent, until, rem)]
    try:
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=shellcmd.scrubbed_env(),
        )
    except OSError as exc:
        raise WaitError(f"{' '.join(cmd)}: {exc}") from None


def _reap_herdr(proc, until, deadline):
    """Collect finished `herdr` process: returns `(status, 0.0)` or `(None, next_spawn_at)`."""
    out, err = proc.communicate()
    try:
        status = parse_herdr_wait_result(
            proc.args[1:], proc.returncode, out, err, until
        )
        return status, 0.0
    except TimeoutWaitError:
        if deadline is not None:
            raise
        return None, time.monotonic() + REARM_BACKOFF_SECONDS


def _terminate_proc(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def wait_for_shell(agent, shell_pid, proc_dir, deadline=None):
    """Wait for `shell_pid` to exit (returns None) or a `herdr` status (`working`/`blocked`)."""
    # Not `done`: herdr answers it at once while the pane stays done, so it would
    # spin; the shell's exit is what ends this wait.
    until = ("working", "blocked")
    try:
        pidfd = os.pidfd_open(shell_pid)
    except ProcessLookupError:
        if proc_dir == Path("/proc"):
            return None
        pidfd = None
    except OSError:
        pidfd = None

    if pidfd is None:
        # No pidfd: bound each herdr wait so the shell's exit is still noticed when
        # the pane never turns `working` or `blocked`.
        while True:
            try:
                return herdr_wait(
                    agent, until, deadline=deadline, timeout_cap=TRANSITION_SECONDS
                )
            except TimeoutWaitError:
                remaining_seconds(deadline)
                if not (proc_dir / str(shell_pid)).exists():
                    return None

    sel = selectors.DefaultSelector()
    proc = None
    herdr_pidfd = None
    next_spawn_at = 0.0
    try:
        sel.register(pidfd, selectors.EVENT_READ, data="shell")
        while True:
            if proc is None and time.monotonic() >= next_spawn_at:
                proc = _start_herdr_wait(agent, until, deadline)
                try:
                    herdr_pidfd = os.pidfd_open(proc.pid)
                except OSError:
                    status, next_spawn_at = _reap_herdr(proc, until, deadline)
                    proc = None
                    if status is not None:
                        return status
                    continue
                sel.register(herdr_pidfd, selectors.EVENT_READ, data="herdr")

            rem = remaining_seconds(deadline)
            if proc is None:
                backoff = max(0.0, next_spawn_at - time.monotonic())
                wait_timeout = backoff if rem is None else min(rem, backoff)
            else:
                wait_timeout = rem
            events = sel.select(timeout=wait_timeout)
            if not events:
                if proc is not None:
                    raise TimeoutWaitError("timed out")
                next_spawn_at = 0.0
                continue
            for key, _ in events:
                if key.data == "shell":
                    return None
                if key.data == "herdr":
                    sel.unregister(herdr_pidfd)
                    _close_fd(herdr_pidfd)
                    herdr_pidfd = None
                    status, next_spawn_at = _reap_herdr(proc, until, deadline)
                    proc = None
                    if status is not None:
                        return status
    finally:
        sel.close()
        _close_fd(pidfd)
        _close_fd(herdr_pidfd)
        _terminate_proc(proc)


def done_file_ready(done_file, launch_ns):
    """True when `done_file` exists and its mtime is strictly newer than `launch_ns`."""
    if not done_file:
        return False
    try:
        st = Path(done_file).stat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise WaitError(f"cannot stat --done-file {done_file}: {exc}") from None
    return st.st_mtime_ns > launch_ns


def parse_iso_utc(stamp):
    """Parse an ISO-8601 timestamp with timezone into a UTC datetime."""
    if not isinstance(stamp, str):
        raise ValueError(
            f"expected timestamp string, got {type(stamp).__name__}: {stamp!r}"
        )
    if not stamp.strip():
        raise ValueError(f"empty timestamp: {stamp!r}")
    dt = datetime.fromisoformat(stamp.strip())
    if dt.tzinfo is None:
        raise ValueError(f"timestamp missing timezone: {stamp!r}")
    return dt.astimezone(UTC)


def pr_is_fresh(created_at, launch_ns):
    """True when `created_at` is at or after the launch second (GitHub stamps are 1s)."""
    created = parse_iso_utc(created_at)
    launch_sec = datetime.fromtimestamp(launch_ns // 1_000_000_000, tz=UTC)
    return created >= launch_sec


def open_pr_for_branch(worktree, branch, launch_ns):
    """First open PR dict for `branch` in `worktree`'s origin repo created at/after launch, else None."""
    if not branch:
        return None
    try:
        slug = shellcmd.origin_slug(worktree)
    except shellcmd.CmdError as exc:
        raise WaitError(str(exc)) from None
    if not slug:
        raise WaitError(f"{worktree}: origin is not a github.com remote")
    tracker = issue_tracker.GhTracker(slug)
    try:
        prs = tracker.open_prs(branch)
    except tracker_core.TrackerError as exc:
        raise WaitError(str(exc)) from None
    for pr in prs:
        if not isinstance(pr, dict):
            raise WaitError(f"open PR entry is not an object: {pr!r}")
        num = pr.get("number")
        if isinstance(num, bool) or not isinstance(num, int):
            raise WaitError(f"open PR entry missing integer number: {pr!r}")
        try:
            created_at = tracker.pr_view(num, "createdAt").get("createdAt")
        except tracker_core.TrackerError as exc:
            raise WaitError(str(exc)) from None
        try:
            if pr_is_fresh(created_at, launch_ns):
                return pr
        except ValueError as exc:
            raise WaitError(f"PR #{num} has unreadable createdAt ({exc})") from None
    return None


def completion_outcome(args, launch_ns):
    """`(outcome, details)` when `--done-file` or open PR on `--branch` is ready, else None."""
    if done_file_ready(args.done_file, launch_ns):
        return "idle_done_file", f"done_file={args.done_file}"
    if args.branch:
        pr = open_pr_for_branch(args.worktree, args.branch, launch_ns)
        if pr is not None:
            return "idle_pr", f"pr={pr.get('number')} url={pr.get('url', '')}".strip()
    return None


def await_transition(agent, deadline):
    """After waited work exits while `agent` was idle, give it a bounded event-driven window
    to enter `working`/`done`/`blocked` before reporting idle with no completion signal."""
    try:
        return herdr_wait(
            agent,
            ("working", "done", "blocked"),
            deadline=deadline,
            timeout_cap=TRANSITION_SECONDS,
        )
    except TimeoutWaitError:
        remaining_seconds(deadline)
        return "idle"


def run_wait(args):
    if not Path(args.worktree).is_dir():
        raise WaitError(f"--worktree is not an existing directory: {args.worktree}")
    launch_ns = time.time_ns()
    deadline = (
        time.monotonic() + args.timeout
        if args.timeout is not None and args.timeout > 0
        else None
    )
    proc_dir = proc_root()
    jobs_dir = Path.home() / ".cache" / "agent-jobs"
    ancestors = own_ancestors()
    waited_for_work = False
    # A `done` status seen already and not yet checked for live work.
    pending = None
    settled = "idle"
    while True:
        if waited_for_work:
            found = completion_outcome(args, launch_ns)
            if found is not None:
                print_result(args.agent, *found)
                return 0
        else:
            status = pending or herdr_wait(
                args.agent, ("idle", "done", "blocked"), deadline=deadline
            )
            pending = None
            if status == "blocked":
                print_result(args.agent, status)
                return 0
            settled = status

        job = live_job(args.worktree, proc_dir, jobs_dir, ancestors)
        if job is not None:
            wait_for_job(job, deadline=deadline)
            waited_for_work = True
            continue
        shell_pid = live_agy_shell(args.worktree, proc_dir, ancestors)
        if shell_pid is not None:
            shell_status = wait_for_shell(
                args.agent, shell_pid, proc_dir, deadline=deadline
            )
            if shell_status == "blocked":
                print_result(args.agent, shell_status)
                return 0
            waited_for_work = shell_status is None
            continue

        if waited_for_work:
            next_status = await_transition(args.agent, deadline)
            if next_status == "blocked":
                print_result(args.agent, next_status)
                return 0
            if next_status == "working":
                waited_for_work = False
                continue
            if next_status == "done":
                # `done` is no proof the work ended: look for live work again.
                pending = "done"
                waited_for_work = False
                continue

        if settled == "done":
            print_result(args.agent, "done")
            return 0
        found = completion_outcome(args, launch_ns)
        if found is not None:
            print_result(args.agent, *found)
            return 0
        print_result(args.agent, "idle_no_pr" if args.branch else "idle")
        return 0


def main(argv=None):
    args = parse_args(argv)
    try:
        return run_wait(args)
    except TimeoutWaitError as exc:
        print_result(args.agent, "timeout", f"reason={exc}")
        return 1
    except WaitError as exc:
        print(f"agy-wait: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
