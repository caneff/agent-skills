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

A second consumer: `implement/gemini-usage-gate.py` imports this file for `read_cache`, `window`,
`CACHE_PATH` and `WEEKLY`; the `agy` fetch and the cache write are the gate's own. Renaming or
changing the contract of any of them breaks that gate, which fails closed (exit 30) and skips
every Gemini pass.
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path

CACHE_PATH = Path.home() / ".cache" / "agent-skills" / "gemini-usage.json"
CACHE_TTL = 30 * 60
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


def main() -> None:
    sys.stdin.buffer.read()
    now = time.time()
    sys.stdout.write(cell(read_cache(now), now))


if __name__ == "__main__":
    main()
