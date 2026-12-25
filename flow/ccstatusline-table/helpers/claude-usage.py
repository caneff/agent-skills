#!/usr/bin/env python3
"""Claude plan-usage cache: the status line's `rate_limits` block, kept for scripts.

Claude Code hands `rate_limits.five_hour` / `.seven_day` (`used_percentage`, `resets_at`
epoch seconds) only to the status-line command, never to a script. `table-statusline.py`
calls `write_cache` on every render; `multi-axis-code-review/claude-usage-gate.py` imports
this file and calls `read_windows`. No credential read and no OAuth usage endpoint
(see `usage-segment.sh`).

The file is `~/.cache/agent-skills/claude-usage.json`:
`{"fetched": <epoch>, "rate_limits": {"five_hour": {...}, "seven_day": {...}},
"sessions": {<session_id>: {<window>: {...}}}}`.

An absent block (non-subscriber, older Claude Code) or a malformed one never replaces a
good reading. Each window merges by what the rendering session saw last time: a reading
that differs from that session's previous render replaces the cached one, lower or higher
(a mid-week usage reset keeps `resets_at` and drops the percentage); one that repeats it
is an idle session redrawing old usage and is ignored. A session's first render only sets
its baseline, unless the cache holds no reading for that window; a render with no
`session_id` counts as first seen. A later `resets_at` is a new window and replaces the
cache; an earlier one is a stale session and is ignored. The file keeps the last
`MAX_SESSIONS` sessions' baselines, oldest dropped first.
`fetched` moves on every valid render, so a steady percentage never ages past `CACHE_TTL`;
it is when a render wrote, not the age of the reading. `read_windows` raises
`Unreadable` for a missing, unparseable, future-dated or older-than-`CACHE_TTL` file or a
malformed window: unknown, never headroom. A reset window reads as 0% used.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

WINDOWS = ("five_hour", "seven_day")
# A render happens every status-line tick (10s) in any live session; ten minutes with no
# render means no session is feeding the cache, so the reading no longer describes now.
CACHE_TTL = 10 * 60
MAX_SESSIONS = 50


def cache_path() -> Path:
    return Path.home() / ".cache/agent-skills/claude-usage.json"


def valid_window(win: object) -> tuple[float, float] | None:
    if not isinstance(win, dict):
        return None
    pct, resets = win.get("used_percentage"), win.get("resets_at")
    for v in (pct, resets):
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
        ):
            return None
    if not 0 <= pct <= 100 or resets <= 0:
        return None
    return float(pct), float(resets)


def merge(old: object, new: dict, seen: object) -> dict:
    prev = valid_window(old)
    if prev is None:
        return new
    cur = valid_window(new)
    if cur[1] != prev[1]:
        return new if cur[1] > prev[1] else old
    last = valid_window(seen)
    return new if last is not None and cur != last else old


def write_cache(session: object, now: float) -> None:
    """Merge `session["rate_limits"]` into the cache; never raises."""
    try:
        block = session.get("rate_limits") if isinstance(session, dict) else None
        if not isinstance(block, dict):
            return
        present = {k: block[k] for k in WINDOWS if k in block}
        if not present or any(valid_window(w) is None for w in present.values()):
            return
        sid = session.get("session_id")
        sid = sid if isinstance(sid, str) and sid else None
        path = cache_path()
        try:
            data = json.loads(path.read_text())
            old = data["rate_limits"]
            old = old if isinstance(old, dict) else {}
            sessions = data.get("sessions")
            sessions = sessions if isinstance(sessions, dict) else {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            old, sessions = {}, {}
        mine = sessions.get(sid) if sid else None
        mine = mine if isinstance(mine, dict) else {}
        limits = {k: merge(old.get(k), w, mine.get(k)) for k, w in present.items()}
        for k in WINDOWS:
            if k not in limits and valid_window(old.get(k)) is not None:
                limits[k] = old[k]
        out = {"fetched": now, "rate_limits": limits}
        if sid:
            sessions.pop(sid, None)  # re-insert last: dict order is recency
            sessions[sid] = {**mine, **present}
            out["sessions"] = dict(list(sessions.items())[-MAX_SESSIONS:])
        elif sessions:
            out["sessions"] = sessions
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out))
        tmp.replace(path)
    except Exception:
        pass


class Unreadable(Exception):
    """No usable reading; the message names why."""


def read_windows(now: float) -> list[tuple[float, float]]:
    """[(used_percentage, resets_at)] per cached window, or raise Unreadable.

    A present but malformed window voids the whole reading; an absent one is left out, and
    no window at all is unreadable. A window whose reset has passed comes back as 0%.
    """
    try:
        data = json.loads(cache_path().read_text())
    except FileNotFoundError:
        raise Unreadable(f"no cache file ({cache_path()})") from None
    except (OSError, ValueError) as exc:
        raise Unreadable(f"cache unreadable: {exc}") from None
    fetched = data.get("fetched") if isinstance(data, dict) else None
    limits = data.get("rate_limits") if isinstance(data, dict) else None
    if isinstance(fetched, bool) or not isinstance(fetched, (int, float)):
        raise Unreadable("cache has no fetched stamp")
    if fetched > now:
        raise Unreadable("cache stamped in the future")
    if now - fetched > CACHE_TTL:
        raise Unreadable(f"cache older than {CACHE_TTL // 60} minutes")
    if not isinstance(limits, dict):
        raise Unreadable("cache has no rate_limits")
    out = []
    for key in WINDOWS:
        if key not in limits:
            continue
        parsed = valid_window(limits[key])
        if parsed is None:
            raise Unreadable(f"{key} window malformed")
        if parsed[1] <= now:
            parsed = (0.0, parsed[1])
        out.append(parsed)
    if not out:
        raise Unreadable("cache holds no window")
    return out
