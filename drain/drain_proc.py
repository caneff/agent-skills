"""Linux `/proc` scan helpers for `drain_worker`'s live shell and job detection."""

import os
from pathlib import Path

import drain_config
import drain_errors


def inside(path, root):
    return path == root or path.startswith(root + os.sep)


def is_agy_proc(pid, cache):
    """Whether `/proc/<pid>` is an `agy` process (`comm == "agy"` or `argv[0]` basename
    is `agy`), cached per scan in `cache`."""
    if pid in cache:
        return cache[pid]
    matched = False
    try:
        if Path(f"/proc/{pid}/comm").read_text().strip() == "agy":
            matched = True
        else:
            argv0 = (
                Path(f"/proc/{pid}/cmdline")
                .read_bytes()
                .split(b"\0", 1)[0]
                .decode(errors="ignore")
            )
            matched = Path(argv0).name == "agy"
    except OSError:
        matched = False
    cache[pid] = matched
    return matched


def _proc_stat(pid):
    """The fields of `/proc/<pid>/stat` after the parenthesised `comm`."""
    return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()


def _proc_cwd(pid):
    return os.path.realpath(Path(f"/proc/{pid}/cwd").readlink())


def _matches_live_shell(pid, root, own_cwd, uptime, ticks, agy_cache):
    """Whether `/proc/<pid>` is a young live shell in `root`: either Claude's
    `SHELL_MARKER` shell (checking the parent's cwd, and `pid`'s when `own_cwd`), or
    an `agy` command shell per #3019 P2 (direct child of `agy`, `pid == sid`, own
    `/proc/<pid>/cwd` inside `root`, regardless of `comm`/`argv[0]`)."""
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
        stat = _proc_stat(pid)
        parent, sid, start = stat[1], stat[3], int(stat[19])
        if uptime - start / ticks > drain_config.BACKGROUND_SHELL_SECONDS:
            return False
        if drain_config.SHELL_MARKER in cmdline:
            if (
                drain_config.SHELL_MARKER
                in Path(f"/proc/{parent}/cmdline").read_bytes()
            ):
                return False
            cwds = [_proc_cwd(parent)]
            if own_cwd:
                cwds.append(_proc_cwd(pid))
            return any(inside(cwd, root) for cwd in cwds)
        return (
            sid == pid
            and is_agy_proc(parent, agy_cache)
            and inside(_proc_cwd(pid), root)
        )
    except OSError:  # it ended while we looked, or is not ours to read
        return False


def live_shell(workspace, own_cwd=False):
    """Whether a Bash tool shell or `agy` command shell, at most `BACKGROUND_SHELL_SECONDS`
    old, has a session running in `workspace` (or below it) (#2350, #3019 P2)."""
    root = os.path.realpath(workspace)
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        pids = [p.name for p in Path("/proc").iterdir() if p.name.isdigit()]
    except OSError as exc:  # a failed look, never "no shell"
        raise drain_errors.DrainError(f"/proc cannot be read: {exc}") from None
    ticks = os.sysconf("SC_CLK_TCK")
    agy_cache = {}
    return any(
        _matches_live_shell(pid, root, own_cwd, uptime, ticks, agy_cache)
        for pid in pids
    )


def live_job(workspace):
    """The name of a `job-run` job still alive whose wrapper runs in `workspace` (or below
    it), else `None`."""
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
            cwd = _proc_cwd(pid)
        except (OSError, ValueError):
            continue
        if inside(cwd, root):
            return name
    return None
