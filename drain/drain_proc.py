"""Linux `/proc` scan helpers for `drain_worker`'s live shell detection."""

import os
import sys
from pathlib import Path

for _dir in ("drain", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_config
import drain_errors
import job_runs


def _proc_cwd(pid):
    return os.path.realpath(Path(f"/proc/{pid}/cwd").readlink())


def _matches_marker_shell(pid, root, own_cwd, uptime, ticks):
    """Whether `/proc/<pid>` is a young Claude `SHELL_MARKER` shell in `root` (checking the
    parent's cwd, and `pid`'s when `own_cwd`)."""
    try:
        if drain_config.SHELL_MARKER not in Path(f"/proc/{pid}/cmdline").read_bytes():
            return False
        _, parent, _, start = job_runs.read_stat_fields(f"/proc/{pid}/stat")
        if uptime - start / ticks > drain_config.BACKGROUND_SHELL_SECONDS:
            return False
        if drain_config.SHELL_MARKER in Path(f"/proc/{parent}/cmdline").read_bytes():
            return False
        cwds = [_proc_cwd(parent)]
        if own_cwd:
            cwds.append(_proc_cwd(pid))
        return any(job_runs.inside(cwd, root) for cwd in cwds)
    except (
        OSError,
        TypeError,
        ValueError,
    ):  # it ended while we looked, or is not ours to read
        return False


def live_shell(workspace, own_cwd=False):
    """Whether a Bash tool shell or `agy` command shell, at most `BACKGROUND_SHELL_SECONDS`
    old, has a session running in `workspace` (or below it) (#2350, #3019 P2)."""
    root = os.path.realpath(workspace)
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        pids = [p.name for p in Path("/proc").iterdir() if p.name.isdigit()]
        ticks = os.sysconf("SC_CLK_TCK")
        if any(
            _matches_marker_shell(pid, root, own_cwd, uptime, ticks) for pid in pids
        ):
            return True
        return (
            job_runs.live_agy_shell(
                root, max_age_seconds=drain_config.BACKGROUND_SHELL_SECONDS
            )
            is not None
        )
    except OSError as exc:  # a failed look, never "no shell"
        raise drain_errors.DrainError(f"/proc cannot be read: {exc}") from None
