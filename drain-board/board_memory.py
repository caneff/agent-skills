"""The machine gauges the board shows. The memory figure is job-run's own `--memory-status`
reading, kept fresh in a background thread so a state read never waits on it; the cores
figure is the load average over the core count, read inline because both calls answer at once."""

import os
import re
import subprocess
import threading
import time

MEMORY_TTL_SECONDS = 10
MEMORY_STALE_SECONDS = 30  # an older reading is not shown as the current one
MEMORY_LINE = re.compile(r"^used=(\d+)M total=(\d+)M claimable=(\d+)M$")
MEMORY = {"at": 0.0, "value": None, "inflight": False}
MEMORY_LOCK = threading.Lock()


def read_memory():
    """`{used, total}` in MiB from `job-run --memory-status`, the measure its admission
    uses, or None when job-run did not answer or answered something else: an unread figure
    is never zero."""
    try:
        done = subprocess.run(
            ["job-run", "--memory-status"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = MEMORY_LINE.match(done.stdout.strip()) if done.returncode == 0 else None
    return {"used": int(m.group(1)), "total": int(m.group(2))} if m else None


def cores_figure():
    """`{used, total}`: the 1-minute load average (one decimal) over the core count, or None
    when either is unread: an unread figure is never zero. Both calls answer at once."""
    try:
        load = os.getloadavg()[0]
    except OSError:
        return None
    total = os.cpu_count()
    return {"used": round(load, 1), "total": total} if total else None


def _refresh_memory():
    value = read_memory()
    with MEMORY_LOCK:
        MEMORY.update(at=time.time(), value=value, inflight=False)


def memory_figure():
    """The last memory reading, at once. One older than `MEMORY_TTL_SECONDS` is read again in
    a thread, so a state read never waits on job-run; None until the first reading arrives,
    whenever the last one failed, and for one older than `MEMORY_STALE_SECONDS` (nothing
    re-reads while no page is open)."""
    with MEMORY_LOCK:
        age = time.time() - MEMORY["at"]
        value = MEMORY["value"] if age <= MEMORY_STALE_SECONDS else None
        if age > MEMORY_TTL_SECONDS and not MEMORY["inflight"]:
            MEMORY["inflight"] = True
            threading.Thread(target=_refresh_memory, daemon=True).start()
    return value
