"""Shared `job-run` worktree liveness scan for `drain` and `implement` (#3015)."""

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
