#!/usr/bin/env python3
"""`agy_wait.py <agent> --worktree <path> [--branch <branch>] [--done-file <path>] [--timeout <seconds>]`:
non-polling event-driven wait for an Antigravity (`agy`) pane.

Designed to run under `job-run --name wait-<agent> -- python3 ~/.agents/skills/implement/agy_wait.py ...`.
Blocks on `herdr agent wait <agent> --until idle --until done --until blocked`:
- On `done` or `blocked`: prints the pane tail and state, then exits 0 immediately.
- On `idle`: checks whether a `job-run` job or `agy` command shell (#3019 P2) is live in
  `--worktree`; if so, waits event-driven and loops back to `herdr agent wait`. Otherwise exits 0
  on `--done-file` (newer than launch), open PR for `--branch`, or `idle_no_pr` with pane tail.
"""

import argparse
import contextlib
import json
import os
import selectors
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common"))
import shellcmd
import tracker as issue_tracker
import tracker_core

TAIL_READ_LINES = 30
TAIL_KEEP_LINES = 15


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
    if args.timeout is not None and args.timeout < 0:
        parser.error("--timeout must be non-negative")
    return args


def remaining_seconds(deadline):
    """Seconds left until `deadline`, or None when unbounded. Raises TimeoutWaitError at <= 0."""
    if deadline is None:
        return None
    rem = deadline - time.monotonic()
    if rem <= 0:
        raise TimeoutWaitError("timed out")
    return rem


def herdr_wait(agent, until, deadline=None):
    """Run `herdr agent wait <agent> --until ...` and return the observed `agent_status`."""
    cmd = ["agent", "wait", agent]
    for status in until:
        cmd.extend(["--until", status])
    rem = remaining_seconds(deadline)
    if rem is not None:
        cmd.extend(["--timeout", str(max(1, int(rem * 1000)))])
    call_timeout = rem + 5 if rem is not None else None
    try:
        r = shellcmd.herdr(cmd, ok=None, timeout=call_timeout)
    except shellcmd.CmdError as exc:
        if rem is not None and "timed out" in str(exc):
            raise TimeoutWaitError(str(exc)) from None
        raise WaitError(str(exc)) from None
    body = {}
    for text in (r.stdout, r.stderr):
        with contextlib.suppress(ValueError):
            body = json.loads(text)
            break
    if r.returncode != 0:
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict) and err.get("code") == "timeout":
            raise TimeoutWaitError(err.get("message") or "timed out waiting for agent")
        detail = (
            (err.get("message") if isinstance(err, dict) else None)
            or (r.stderr or r.stdout).strip()
            or f"exit {r.returncode}"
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


def jobs_root():
    override = os.environ.get("AGY_WAIT_JOBS_DIR")
    return Path(override) if override else Path.home() / ".cache" / "agent-jobs"


def inside(path, root):
    return Path(os.path.realpath(path)).is_relative_to(Path(os.path.realpath(root)))


def read_stat_fields(stat_path):
    """`(state, ppid, sid)` from a Linux `/proc/<pid>/stat` file, or None."""
    _, sep, tail = stat_path.read_text(encoding="utf-8", errors="replace").rpartition(
        ")"
    )
    if not sep:
        return None
    fields = tail.split()
    if len(fields) < 4:
        return None
    return fields[0], int(fields[1]), int(fields[3])


def own_ancestors():
    """PIDs of this process and its ancestors in the real `/proc` tree."""
    ancestors = {os.getpid(), os.getppid()}
    cur = os.getppid()
    real_proc = Path("/proc")
    while cur > 1:
        try:
            parsed = read_stat_fields(real_proc / str(cur) / "stat")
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
    root = os.path.realpath(worktree)
    try:
        entries = sorted(jobs_dir.iterdir(), key=lambda p: p.name)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise WaitError(f"cannot read jobs directory {jobs_dir}: {exc}") from None
    for run in entries:
        if not run.is_dir() or (run / "exit").exists():
            continue
        try:
            pid = int((run / "pid").read_text(encoding="utf-8").strip())
            if pid in ancestors:
                continue
            cmdline = (proc_dir / str(pid) / "cmdline").read_bytes()
            if b"job-run" not in cmdline:
                continue
            cwd = os.path.realpath((proc_dir / str(pid) / "cwd").readlink())
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return run.name
    return None


def wait_for_job(job_name, deadline=None):
    """Block on `job-run --wait <job_name>` until the job is no longer alive."""
    rem = remaining_seconds(deadline)
    try:
        r = shellcmd.run(["job-run", "--wait", job_name], ok=None, timeout=rem)
    except shellcmd.CmdError as exc:
        if rem is not None and "timed out" in str(exc):
            raise TimeoutWaitError(str(exc)) from None
        raise WaitError(str(exc)) from None
    if r.returncode not in (0, 11, 12):
        detail = (r.stderr or r.stdout).strip() or f"exit {r.returncode}"
        raise WaitError(f"job-run --wait {job_name}: {detail}")


def is_agy_process(pid, proc_dir):
    """True when `pid` in `proc_dir` is an `agy` process."""
    p = proc_dir / str(pid)
    try:
        if (p / "comm").read_text(encoding="utf-8", errors="replace").strip() == "agy":
            return True
    except OSError:
        return False
    try:
        arg0 = (p / "cmdline").read_bytes().split(b"\0", 1)[0]
    except OSError:
        return False
    return bool(arg0) and Path(arg0.decode("utf-8", "replace")).name == "agy"


def live_agy_shell(worktree, proc_dir, ancestors):
    """PID of a live `agy` command shell in `worktree` per #3019 P2, else None.

    Matches a direct child of an `agy` process (`ppid == agy_pid`) that is its own
    session leader (`pid == sid`) and has `/proc/<pid>/cwd` inside `worktree`,
    regardless of `comm` or `argv[0]` (bash exec-optimizes simple commands).
    """
    root = os.path.realpath(worktree)
    try:
        entries = sorted(
            (p for p in proc_dir.iterdir() if p.name.isdigit()),
            key=lambda p: int(p.name),
        )
    except OSError as exc:
        raise WaitError(f"cannot read proc directory {proc_dir}: {exc}") from None
    for p in entries:
        pid = int(p.name)
        if pid in ancestors:
            continue
        try:
            parsed = read_stat_fields(p / "stat")
            if parsed is None:
                continue
            state, ppid, sid = parsed
            if state == "Z" or sid != pid:
                continue
            if not is_agy_process(ppid, proc_dir):
                continue
            cwd = os.path.realpath((p / "cwd").readlink())
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return pid
    return None


def _close_fd(fd):
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)


def wait_for_shell(agent, shell_pid, proc_dir, deadline=None):
    """Wait event-driven for `shell_pid` to exit OR `herdr` to report `working`."""
    try:
        pidfd = os.pidfd_open(shell_pid)
    except ProcessLookupError:
        if proc_dir == Path("/proc"):
            return
        pidfd = None
    except OSError:
        pidfd = None

    if pidfd is None:
        herdr_wait(agent, ("working",), deadline=deadline)
        return

    cmd = ["herdr", "agent", "wait", agent, "--until", "working"]
    rem = remaining_seconds(deadline)
    if rem is not None:
        cmd.extend(["--timeout", str(max(1, int(rem * 1000)))])
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=shellcmd.scrubbed_env(),
        )
    except OSError as exc:
        _close_fd(pidfd)
        raise WaitError(f"herdr {' '.join(cmd)}: {exc}") from None
    herdr_pidfd = None
    sel = selectors.DefaultSelector()
    try:
        sel.register(pidfd, selectors.EVENT_READ, data="shell")
        try:
            herdr_pidfd = os.pidfd_open(proc.pid)
        except OSError:
            if proc.poll() == 0:
                return
        else:
            sel.register(herdr_pidfd, selectors.EVENT_READ, data="herdr")

        while True:
            rem = remaining_seconds(deadline)
            events = sel.select(timeout=rem)
            if not events:
                raise TimeoutWaitError("timed out")
            for key, _ in events:
                if key.data == "shell":
                    return
                if key.data == "herdr":
                    sel.unregister(herdr_pidfd)
                    _close_fd(herdr_pidfd)
                    herdr_pidfd = None
                    if proc.wait() == 0:
                        return
    finally:
        sel.close()
        _close_fd(pidfd)
        _close_fd(herdr_pidfd)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()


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


def open_pr_for_branch(worktree, branch):
    """First open PR dict for `branch` in `worktree`'s origin repo, or None."""
    if not branch:
        return None
    try:
        slug = shellcmd.origin_slug(worktree)
    except shellcmd.CmdError as exc:
        raise WaitError(str(exc)) from None
    if not slug:
        raise WaitError(f"{worktree}: origin is not a github.com remote")
    try:
        prs = issue_tracker.GhTracker(slug).open_prs(branch)
    except tracker_core.TrackerError as exc:
        raise WaitError(str(exc)) from None
    return prs[0] if prs else None


def run_wait(args):
    launch_ns = time.time_ns()
    deadline = (
        time.monotonic() + args.timeout
        if args.timeout is not None and args.timeout > 0
        else None
    )
    proc_dir = proc_root()
    jobs_dir = jobs_root()
    ancestors = own_ancestors()
    while True:
        status = herdr_wait(args.agent, ("idle", "done", "blocked"), deadline=deadline)
        if status in ("done", "blocked"):
            print_result(args.agent, status)
            return 0
        job = live_job(args.worktree, proc_dir, jobs_dir, ancestors)
        if job is not None:
            wait_for_job(job, deadline=deadline)
            continue
        shell_pid = live_agy_shell(args.worktree, proc_dir, ancestors)
        if shell_pid is not None:
            wait_for_shell(args.agent, shell_pid, proc_dir, deadline=deadline)
            continue
        if done_file_ready(args.done_file, launch_ns):
            print_result(args.agent, "idle_done_file", f"done_file={args.done_file}")
            return 0
        pr = open_pr_for_branch(args.worktree, args.branch)
        if pr is not None:
            details = f"pr={pr.get('number')} url={pr.get('url', '')}".strip()
            print_result(args.agent, "idle_pr", details)
            return 0
        print_result(args.agent, "idle_no_pr")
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
