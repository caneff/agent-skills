#!/usr/bin/env python3
"""Claude usage gate: may the review axes spawn?

Run before `SKILL.md` § 4 spawns the axes (`references/usage-limit.md`). Reads the
cache the status line writes (`flow/ccstatusline-table/helpers/claude-usage.py`); it
never reads credentials or the OAuth usage endpoint. One line on stdout, and an exit status the caller branches on:

  0   proceed — the worst window is under BLOCK_PERCENT
  20  capped — the worst window is at or above BLOCK_PERCENT; spawn no axis. The line
      carries the reset time of the last blocking window, which goes into the report
  30  unknown — the line names why (no cache, older than the helper's CACHE_TTL, a
      malformed window); this is not headroom. A reset window is not unknown: it
      reads as 0%. The caller still spawns (the 429 path in
      `references/usage-limit.md` covers a limit hit mid-round) and says the usage
      was unread

BLOCK_PERCENT leaves a few points because a three-axis round spends several percent of a
window; at 100 it would start axes that die on their first turn.

A lift (Chris, 2026-12-17): while LIFT_FILE holds a Unix time still ahead, a capped
reading proceeds (exit 0) and its line says `lifted until <time>`. It ends on its own at
that time, so it is written with the blocking window's reset. An unreadable file is no
lift, and a lift never turns an unknown reading into a known one.
"""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

HELPER = (
    Path(__file__).resolve().parent.parent
    / "flow/ccstatusline-table/helpers/claude-usage.py"
)
BLOCK_PERCENT = 95
LIFT_FILE = Path.home() / ".cache/agent-skills/claude-usage-gate-lift"

PROCEED, CAPPED, UNKNOWN = 0, 20, 30


def lifted_until(now: float) -> float | None:
    """The end of a lift still running at `now`, or None."""
    try:
        until = float(LIFT_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    return until if until > now else None


def load_helper():
    spec = importlib.util.spec_from_file_location("claude_usage", HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def format_verdict(
    source: str, pct: float, resets: float, now: float
) -> tuple[int, str]:
    """`(status, line)` for a usage reading `pct` resetting at `resets`."""
    if pct >= BLOCK_PERCENT:
        verdict, status = f"at or above {BLOCK_PERCENT}%", CAPPED
    else:
        verdict, status = "ok", PROCEED
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(resets))
    word = "resets" if resets > now else "reset"  # past: a reset window
    line = f"{source} {pct:g}% {verdict}, {word} {when}"
    until = lifted_until(now) if status == CAPPED else None
    if until is not None:
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(until))
        return PROCEED, f"{line}; gate lifted until {stamp}"
    return status, line


def check() -> tuple[int, str]:
    helper = load_helper()
    now = time.time()
    try:
        windows = helper.read_windows(now)
    except helper.Unreadable as exc:
        return UNKNOWN, f"claude usage unknown: {exc}"
    pct = max(p for p, _ in windows)
    if pct >= BLOCK_PERCENT:
        # The block lifts when every window at or above the ceiling has reset.
        resets = max(r for p, r in windows if p >= BLOCK_PERCENT)
    else:
        resets = max(r for p, r in windows if p == pct)
    return format_verdict("claude usage", pct, resets, now)


def main() -> int:
    # Any failure is exit 30: a crash's own exit 1 is a status the caller has no rule for.
    try:
        status, line = check()
    except Exception as exc:
        status, line = UNKNOWN, f"claude usage unknown: {type(exc).__name__}: {exc}"
    print(line)
    return status


if __name__ == "__main__":
    sys.exit(main())
