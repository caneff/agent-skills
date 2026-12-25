#!/usr/bin/env python3
"""Gemini quota cell for the table statusline, and the cached reading behind it.

The reading is `agy -p "/usage" --output-format json`: `command.data.groups[].buckets[]`, the
buckets `gemini-weekly` and `gemini-5h`, each with a `remaining_fraction` and a `reset_time`.
Gemini Neon, Carbon, Helium and Hydrogen share that group (checked 2026-12-22). A bucket that
is missing, has no finite fraction from 0 to 1, or whose `reset_time` is unreadable or passed
is no reading, never headroom. One exception, by Chris's ruling: a fraction of exactly 1 with
the reset `1970-01-01T00:00:00Z` is how `agy` reports a window nothing has drawn on yet. That
pair is 0% used, its reset UNUSED_RESET (the window starts at first use). A `1970` reset
with any other fraction, or none, stays no reading.

Prints one cell, `5h 3% · 7d 12% 6d`: percent used of each window, then the time to the weekly
reset (none for an unused week). A window with no reading is `?`, and so is the whole cell
with no fresh cache.

A render only reads the cache and starts no process: `agy` with no login opens a Google
sign-in page on the desktop, and a statusline redraws unasked. The cache is written by
`implement/gemini-usage-gate.py --refresh`, every 15 minutes
(`flow/systemd/gemini-usage-refresh.timer`).

With no fresh reading and no refresh token in the token file (`common/agy_session.py`
`login_problem`, which only reads that file), the cell is `login`: no refresh can work
until `agy` is signed in again. A fresh cache is shown whatever the token says.

When stdin carries `quota` buckets (Antigravity CLI pipes them on every render), valid ones
take precedence per bucket, with `~/.cache/agent-skills/gemini-usage.json` as fallback.
Otherwise stdin is ignored.

`implement/gemini-usage-gate.py` imports this file for `read_cache`, `window`, `CACHE_PATH`
and `WEEKLY`. Changing the contract of any of them breaks that reader, which fails closed
(exit 30): the cell stops refreshing and fresh-eyes gets no reading.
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
UNUSED_RESET = 0.0


def countdown(seconds: float) -> str:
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
    if reset.tzinfo is None:
        return None
    if reset.timestamp() == UNUSED_RESET and left == 1:
        return 0.0, UNUSED_RESET
    if reset.timestamp() <= now:
        return None
    # Rounded: (1 - 0.34) * 100 is 65.99999999999999.
    return round((1 - left) * 100, 4), reset.timestamp()


def cell(buckets: dict | None, now: float) -> str:
    weekly = window(buckets, WEEKLY, now)
    five = window(buckets, FIVE_HOUR, now)
    if weekly is None and five is None:
        return "?"
    five_text = f"{int(five[0])}%" if five else "?"
    if weekly is None:
        week_text = "?"
    elif weekly[1] == UNUSED_RESET:
        week_text = f"{int(weekly[0])}%"
    else:
        week_text = f"{int(weekly[0])}% {countdown(weekly[1] - now)}"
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


def login_problem() -> str | None:
    """`common/agy_session.py`'s check of the token file, imported on use: this file otherwise
    stands alone, and `implement/gemini-usage-gate.py` loads it by path."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
    import agy_session

    return agy_session.login_problem()


def stdin_quota(raw: bytes) -> dict | None:
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    quota = data.get("quota")
    return quota if isinstance(quota, dict) else None


def merge_buckets(live: dict | None, cached: dict | None, now: float) -> dict | None:
    merged = dict(cached) if isinstance(cached, dict) else {}
    if isinstance(live, dict):
        for bucket_id in (WEEKLY, FIVE_HOUR):
            if window(live, bucket_id, now) is not None:
                merged[bucket_id] = live[bucket_id]
    return merged or None


def main() -> None:
    raw = sys.stdin.buffer.read()
    now = time.time()
    buckets = merge_buckets(stdin_quota(raw), read_cache(now), now)
    text = cell(buckets, now)
    if text == "?" and login_problem():
        text = "login"
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
