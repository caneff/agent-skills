#!/usr/bin/env python3
"""Gemini quota cell for the table statusline, and the cached reading behind it.

The reading is `agy -p "/usage" --output-format json`: `command.data.groups[].buckets[]`, the
buckets `gemini-weekly` and `gemini-5h`, each with a `remaining_fraction` and a `reset_time`.
Gemini Neon, Carbon and Hydrogen share that group. A bucket that is missing, has no finite fraction
from 0 to 1, or whose `reset_time` is unreadable or already passed (`1970-01-01T00:00:00Z` is how
`agy` reports no reading) is no reading, never headroom.

Prints one cell, `5h 3% · 7d 12% 6d`: percent used of each window, then the time to the weekly
reset. A window with no reading is `?`, and with no fresh cache the whole cell is `?`.

A render only reads the cache: it never calls `agy` and starts no process. `agy` with no login
opens a Google sign-in page on the desktop, and a statusline redraws unasked. The cache is written
by `implement/gemini-usage-gate.py`, so with no gate run in the last 30 minutes the cell is `?`.

Stdin is ignored (the table fans the session JSON out to every helper).

A second consumer: `implement/gemini-usage-gate.py` imports this file and calls `read_cache`,
`fetch_live`, `write_cache`, `window` and `complete`. Renaming or changing the contract of any of
them breaks that gate, which fails closed (exit 30) and skips every Gemini pass.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

CACHE_PATH = Path.home() / ".cache" / "agent-skills" / "gemini-usage.json"
CACHE_TTL = 30 * 60
# A healthy reply takes about 2s; a loaded box gets room, since a spurious timeout skips a pass.
AGY_TIMEOUT = 30
WEEKLY, FIVE_HOUR = "gemini-weekly", "gemini-5h"


def countdown(seconds: float) -> str:
    """Leading unit only — `6d`, `3h`, `20m` — matching the Claude cell."""
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return "1m"


def window(buckets: object, bucket_id: str, now: float) -> tuple[float, float] | None:
    """`(percent used, reset epoch)` of the bucket `bucket_id`, or None when it holds no reading.
    The one validator behind both the cell and `implement/gemini-usage-gate.py`."""
    bucket = buckets.get(bucket_id) if isinstance(buckets, dict) else None
    if not isinstance(bucket, dict):
        return None
    left, when = bucket.get("remaining_fraction"), bucket.get("reset_time")
    if isinstance(left, bool) or not isinstance(left, (int, float)):
        return None
    if not 0 <= left <= 1:  # NaN fails both comparisons
        return None
    try:
        reset = datetime.fromisoformat(when)
    except (TypeError, ValueError):
        return None
    if reset.tzinfo is None or reset.timestamp() <= now:
        return None  # rolled over, or the 1970 of a window `agy` has no reading for
    # Rounded: (1 - 0.3) * 100 is 70.00000000000001.
    return round((1 - left) * 100, 4), reset.timestamp()


def complete(buckets: object, now: float) -> bool:
    """Both Gemini windows hold a reading."""
    return all(window(buckets, b, now) for b in (WEEKLY, FIVE_HOUR))


def cell(buckets: dict | None, now: float) -> str:
    weekly = window(buckets, WEEKLY, now)
    five = window(buckets, FIVE_HOUR, now)
    if weekly is None and five is None:
        return "?"
    five_text = f"{int(five[0])}%" if five else "?"
    week_text = f"{int(weekly[0])}% {countdown(weekly[1] - now)}" if weekly else "?"
    return f"5h {five_text} · 7d {week_text}"


def read_cache(now: float) -> dict | None:
    """The cached buckets by id, or None if missing, stale or unreadable."""
    try:
        data = json.loads(CACHE_PATH.read_text())
        age = now - data["fetchedAt"]
        buckets = data["buckets"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (math.isfinite(age) and age <= CACHE_TTL):
        return None
    return buckets if isinstance(buckets, dict) else None


def write_cache(buckets: dict, now: float) -> None:
    """Write the cache atomically — a reader must never see a torn file."""
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"fetchedAt": now, "buckets": buckets}))
        tmp.replace(CACHE_PATH)
    except OSError:
        pass


def parse_reply(text: str) -> dict | None:
    """The buckets by id of an `agy -p /usage` JSON reply, or None when it is not a successful one."""
    try:
        reply = json.loads(text)
        if reply["status"] != "SUCCESS":
            return None
        return {
            b["id"]: b
            for group in reply["command"]["data"]["groups"]
            for b in group["buckets"]
        }
    except (ValueError, KeyError, TypeError):
        return None


def fetch_live() -> dict | None:
    """The buckets of a fresh `agy -p /usage`, or None. Costs no model turn."""
    try:
        proc = subprocess.Popen(
            ["agy", "-p", "/usage", "--output-format", "json"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=Path.home(),  # not whatever project the caller happens to sit in
            start_new_session=True,
            text=True,
        )
    except OSError:
        return None
    try:
        out, _ = proc.communicate(timeout=AGY_TIMEOUT)
    except subprocess.TimeoutExpired:
        # The whole group: a child of `agy` holding the pipe would keep communicate() waiting.
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return None
    return parse_reply(out) if proc.returncode == 0 else None


def main() -> None:
    sys.stdin.buffer.read()
    now = time.time()
    sys.stdout.write(cell(read_cache(now), now))


if __name__ == "__main__":
    main()
