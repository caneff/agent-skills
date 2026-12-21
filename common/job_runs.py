"""Shared `job-run` and `agy` command-shell liveness scans for `drain` and `implement` (#3015, #3075)."""

import os
from pathlib import Path


def inside(path, root):
    """True when `path` equals `root` or sits inside it (with realpath normalization)."""
    return Path(os.path.realpath(path)).is_relative_to(Path(os.path.realpath(root)))


def live_job(workspace, jobs_dir, proc_dir=Path("/proc"), exclude_pids=()):
    """Name of a `job-run` job still alive whose wrapper `cwd` is inside `workspace`, else None.

    Raises `OSError` when `jobs_dir` exists and cannot be listed (never reads an unreadable jobs
    directory as "no job"). Missing `jobs_dir` (`FileNotFoundError`) returns None.
    """
    root = os.path.realpath(workspace)
    try:
        entries = sorted(Path(jobs_dir).iterdir(), key=lambda p: p.name)
    except FileNotFoundError:
        return None
    excluded = set(exclude_pids)
    for run in entries:
        if not run.is_dir() or (run / "exit").exists():
            continue
        try:
            pid = int((run / "pid").read_text(encoding="utf-8").strip())
            if pid in excluded:
                continue
            cmdline = (Path(proc_dir) / str(pid) / "cmdline").read_bytes()
            if b"job-run" not in cmdline:
                continue
            cwd = os.path.realpath((Path(proc_dir) / str(pid) / "cwd").readlink())
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return run.name
    return None


def read_stat_fields(stat_path):
    """`(state, ppid, sid, start_ticks)` from a Linux `/proc/<pid>/stat` file, or None when it
    is unparseable. `start_ticks` is None when the file is too short to hold it."""
    _, sep, tail = (
        Path(stat_path).read_text(encoding="utf-8", errors="replace").rpartition(")")
    )
    fields = tail.split()
    if not sep or len(fields) < 4:
        return None
    start = int(fields[19]) if len(fields) > 19 else None
    return fields[0], int(fields[1]), int(fields[3]), start


def is_agy_proc(pid, proc_dir=Path("/proc"), cache=None):
    """Whether `pid` in `proc_dir` is an `agy` process (`comm == "agy"` or `argv[0]` basename is
    `agy`); `cache` (a dict) memoizes the answer for one scan."""
    if cache is not None and pid in cache:
        return cache[pid]
    p = Path(proc_dir) / str(pid)
    matched = False
    try:
        if (p / "comm").read_text(encoding="utf-8", errors="replace").strip() == "agy":
            matched = True
        else:
            arg0 = (p / "cmdline").read_bytes().split(b"\0", 1)[0]
            matched = bool(arg0) and Path(arg0.decode("utf-8", "replace")).name == "agy"
    except OSError:
        matched = False
    if cache is not None:
        cache[pid] = matched
    return matched


def live_agy_shell(
    workspace, proc_dir=Path("/proc"), exclude_pids=(), max_age_seconds=None
):
    """PID of a live `agy` command shell whose cwd is inside `workspace`, else None (#3019 P2).

    Matches a direct child of an `agy` process (`ppid == agy_pid`) that is its own session leader
    (`pid == sid`), regardless of `comm` or `argv[0]` (bash exec-optimizes simple commands). With
    `max_age_seconds`, a shell older than that (by `/proc/uptime`) is ignored; None means no age
    limit. Raises `OSError` when `proc_dir` (or `/proc/uptime`, when an age limit is set) cannot be
    read: a failed look is never "no shell".
    """
    root = os.path.realpath(workspace)
    proc_dir = Path(proc_dir)
    entries = sorted(
        (p for p in proc_dir.iterdir() if p.name.isdigit()), key=lambda p: int(p.name)
    )
    if max_age_seconds is not None:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        ticks = os.sysconf("SC_CLK_TCK")
    excluded = set(exclude_pids)
    cache = {}
    for p in entries:
        pid = int(p.name)
        if pid in excluded:
            continue
        try:
            parsed = read_stat_fields(p / "stat")
            if parsed is None:
                continue
            state, ppid, sid, start = parsed
            if state == "Z" or sid != pid:
                continue
            if max_age_seconds is not None and (
                start is None or uptime - start / ticks > max_age_seconds
            ):
                continue
            if not is_agy_proc(ppid, proc_dir, cache):
                continue
            cwd = os.path.realpath((p / "cwd").readlink())
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return pid
    return None
