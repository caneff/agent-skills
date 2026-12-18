"""Linux `/proc` helpers for `drain_worker`'s live shell and job detection."""

import os
from pathlib import Path

import drain_config


def inside(path, root):
    return path == root or path.startswith(root + os.sep)


def is_agy_proc(pid, cache=None):
    """Whether `/proc/<pid>` is an `agy` process (`comm == "agy"` or `argv[0]` basename
    is `agy`), cached per scan in `cache`."""
    if cache is not None and pid in cache:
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
    if cache is not None:
        cache[pid] = matched
    return matched


def proc_stat(pid):
    """The fields of `/proc/<pid>/stat` after the parenthesised `comm`."""
    return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()


def proc_cwd(pid):
    return os.path.realpath(Path(f"/proc/{pid}/cwd").readlink())


def matches_live_shell(pid, root, own_cwd, uptime, ticks, agy_cache):
    """Whether `/proc/<pid>` is a young live shell in `root`: either Claude's
    `SHELL_MARKER` shell (checking the parent's cwd, and `pid`'s when `own_cwd`), or
    an `agy` command shell per #3019 P2 (direct child of `agy`, `pid == sid`, own
    `/proc/<pid>/cwd` inside `root`, regardless of `comm`/`argv[0]`)."""
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
        stat = proc_stat(pid)
        parent, sid, start = stat[1], stat[3], int(stat[19])
        if uptime - start / ticks > drain_config.BACKGROUND_SHELL_SECONDS:
            return False
        if drain_config.SHELL_MARKER in cmdline:
            if (
                drain_config.SHELL_MARKER
                in Path(f"/proc/{parent}/cmdline").read_bytes()
            ):
                return False
            cwds = [proc_cwd(parent)]
            if own_cwd:
                cwds.append(proc_cwd(pid))
            return any(inside(cwd, root) for cwd in cwds)
        return (
            sid == pid
            and is_agy_proc(parent, agy_cache)
            and inside(proc_cwd(pid), root)
        )
    except OSError:  # it ended while we looked, or is not ours to read
        return False
