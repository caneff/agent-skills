#!/usr/bin/env python3
"""Gemini usage reader: the weekly window's percent used, read from `agy -p /usage`.

Two command-line modes, and the reader fresh-eyes loads (`reading`, `live_windows`). The file kept
its name when the review wave's Gemini pass, the launch gate it was written for, was retired
(#2582): the refresh timer and fresh-eyes name it.

Percent used is `1 - remaining_fraction` of the `gemini-weekly` bucket; the `gemini-5h` bucket is
the status line's to show and `live_windows` returns it beside the weekly one.

`--refresh` is the timer's call (`flow/systemd/gemini-usage-refresh.timer`, every 15 minutes): it
reads `agy -p /usage` live, writes the cache the status line's
`flow/ccstatusline-table/helpers/gemini-usage.py` shows, and exits, 0 refreshed or 30 with the
reason. This file stays the cache's only writer.

`--percent` prints the weekly percentage used and its reset time (`12.5 1790000000`), or `unknown`
with exit 30, and is always 0 or 30. It ignores the cache and reads live. The reset time names the
window, so two readings of different windows are never subtracted.

Any other argument list, none included, is 30 with a usage line.

A live reading that fails raises `agy_session.UsageUnread` naming the case (launch error, refused
launch, timeout, non-zero exit, non-SUCCESS status, unparseable reply, no weekly bucket, or one
with no current reading), for `reading(live_only=True)` and `live_windows`; `reading()` on the
cached path answers None instead. `--percent` puts the reason on stderr, `--refresh` in its line.

A missing, stale or malformed weekly reading is no reading, never headroom. That includes a missing
`gemini-weekly` bucket, a missing fraction and a `1970-01-01` reset, except the unused week: a
fraction of exactly 1 with that reset is 0% used (`gemini-usage.py` § docstring), its `--percent`
reading `0 0`.

No `agy` without a login (`common/agy_session.py`): when
`~/.gemini/antigravity-cli/antigravity-oauth-token` holds no refresh token nothing starts `agy`,
and `--refresh` says `agy not logged in: ...`.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

HELPER = (
    Path(__file__).resolve().parent.parent
    / "flow/ccstatusline-table/helpers/gemini-usage.py"
)

# A healthy `agy -p /usage` takes about 2s; a loaded box gets room, since a spurious timeout
# loses a reading.
AGY_TIMEOUT = 30

PROCEED, UNKNOWN = 0, 30


class Verdict(NamedTuple):
    """A mode's answer: its exit status and its line."""

    status: int
    line: str


def agy_session():
    """`common/agy_session.py`, imported on first use, not at the top: `--percent` stays a file that
    runs on its own, and a missing sibling is that call's own error."""
    common = str(Path(__file__).resolve().parent.parent / "common")
    if common not in sys.path:
        sys.path.insert(0, common)
    import agy_session

    return agy_session


def load_helper():
    spec = importlib.util.spec_from_file_location("gemini_usage", HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def parse_reply(text: str) -> dict:
    """The buckets by id of an `agy -p /usage` JSON reply. Raises UsageUnread when it is not a
    successful one."""
    unread = agy_session().UsageUnread
    try:
        reply = json.loads(text)
        status = reply["status"]
        if status != "SUCCESS":
            raise unread(f"`agy -p /usage` replied with status {status!r}")
        return {
            b["id"]: b
            for group in reply["command"]["data"]["groups"]
            for b in group["buckets"]
        }
    except (ValueError, KeyError, TypeError) as exc:
        raise unread(
            f"`agy -p /usage` gave an unparseable reply ({type(exc).__name__}: {exc})"
        ) from None


def fetch_live() -> dict:
    """The buckets of a fresh `agy -p /usage`; raises UsageUnread without them. Costs no model
    turn. Without a login `agy` is never started (`agy_session.launch_env`): it would open a
    sign-in page."""
    session = agy_session()  # outside the try: a failed import is its own error
    try:
        with session.launch_env() as env:
            proc = subprocess.Popen(
                ["agy", "-p", "/usage", "--output-format", "json"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=Path.home(),  # not whatever project the caller happens to sit in
                env=env,
                start_new_session=True,
                text=True,
            )
            try:
                out, _ = proc.communicate(timeout=AGY_TIMEOUT)
            except subprocess.TimeoutExpired:
                # The whole group: a child of `agy` holding the pipe would keep communicate()
                # waiting.
                with contextlib.suppress(OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate()
                raise session.UsageUnread(
                    f"`agy -p /usage` timed out after {AGY_TIMEOUT:g}s"
                ) from None
    except OSError as exc:
        raise session.UsageUnread(f"cannot launch `agy`: {exc}") from None
    except session.Refused as exc:
        raise session.UsageUnread(f"launch refused: {exc}") from None
    if proc.returncode != 0:
        raise session.UsageUnread(f"`agy -p /usage` exited {proc.returncode}")
    return parse_reply(out)


def fetch_weekly(helper, now: float) -> tuple[dict, tuple[float, float]]:
    """(the buckets of one `fetch_live`, their weekly reading); raises UsageUnread without
    both."""
    buckets = fetch_live()
    weekly = helper.window(buckets, helper.WEEKLY, now)
    if weekly is not None:
        return buckets, weekly
    unread = agy_session().UsageUnread
    bucket = buckets.get(helper.WEEKLY)
    if not isinstance(bucket, dict):
        raise unread(f"no {helper.WEEKLY} bucket in the `agy -p /usage` reply")
    raise unread(
        f"no current reading in {helper.WEEKLY}: remaining_fraction "
        f"{bucket.get('remaining_fraction')!r}, reset_time {bucket.get('reset_time')!r}"
    )


def write_cache(path: Path, buckets: dict, now: float) -> None:
    """Write the status line's cache atomically: a reader must never see a torn file."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"fetchedAt": now, "buckets": buckets}))
        tmp.replace(path)
    except OSError:
        pass


def reading(live_only: bool = False) -> tuple[float, float] | None:
    """(weekly percent used, its reset time) from the cache, refreshed from `agy`
    when it is missing, stale or holds no weekly reading, or None when no fresh weekly
    reading exists. `live_only` skips the cache: a reading taken around an event must
    not be older than the event, and a failed one raises UsageUnread instead of None."""
    helper = load_helper()
    now = time.time()
    buckets = None if live_only else helper.read_cache(now)
    weekly = helper.window(buckets, helper.WEEKLY, now)
    if weekly is None:
        try:
            buckets, weekly = fetch_weekly(helper, now)
        except agy_session().UsageUnread:
            if live_only:
                raise
            return None
        write_cache(helper.CACHE_PATH, buckets, now)
    return weekly


def live_windows() -> tuple[tuple[float, float], tuple[float, float] | None]:
    """One live `agy -p /usage`: (weekly, five-hour), each (percent used, reset time), the
    five-hour one None when that window holds no reading. Skips the cache, raises UsageUnread
    with no weekly reading and writes the cache with one, as `reading(live_only=True)` does."""
    helper = load_helper()
    now = time.time()
    buckets, weekly = fetch_weekly(helper, now)
    write_cache(helper.CACHE_PATH, buckets, now)
    return weekly, helper.window(buckets, helper.FIVE_HOUR, now)


def refresh() -> Verdict:
    """Read `agy -p /usage` live and write the cache: the status cell's feed. It starts nothing
    without a login."""
    problem = agy_session().login_problem()
    if problem:
        return Verdict(UNKNOWN, problem)
    helper = load_helper()
    now = time.time()
    try:
        buckets, _ = fetch_weekly(helper, now)
    except agy_session().UsageUnread as exc:
        return Verdict(UNKNOWN, f"gemini usage unknown: no fresh weekly reading: {exc}")
    write_cache(helper.CACHE_PATH, buckets, now)
    try:  # write_cache swallows a failed write, and an older cache would read as fresh
        written = json.loads(helper.CACHE_PATH.read_text())["fetchedAt"] == now
    except (OSError, ValueError, KeyError, TypeError):
        written = False
    if not written:
        return Verdict(
            UNKNOWN,
            f"gemini usage unknown: the cache {helper.CACHE_PATH} was not written",
        )
    return Verdict(PROCEED, "gemini usage cache refreshed")


USAGE = "usage: gemini-usage-gate.py --percent | --refresh"
# The flag sets one invocation may carry.
MODES = ({"percent"}, {"refresh"})


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


class Once(argparse.Action):
    """Set the flag, refusing a repeated one."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest):
            parser.error(f"{option_string} given twice")
        setattr(namespace, self.dest, True)


def parse(argv: list[str]) -> argparse.Namespace:
    """The arguments in any flag order, or UsageError. No `--help` and no abbreviations: argparse's
    own exit 0 for help would read as proceed, and its exit 2 for an error is no status a caller has
    a rule for, so `main` maps every refusal to 30."""
    p = Parser(add_help=False, allow_abbrev=False)
    for flag in ("percent", "refresh"):
        p.add_argument(f"--{flag}", action=Once, nargs=0, default=False)
    args = p.parse_args(argv)
    given = {k for k, v in vars(args).items() if v}
    if given not in MODES:
        raise UsageError(f"unsupported combination: {sorted(given)}")
    return args


def main() -> int:
    # Any failure is exit 30: a crash's own exit 1 is a status neither caller
    # has a rule for, and an unread reading is not headroom.
    try:
        args = parse(sys.argv[1:])
    except UsageError as exc:
        print(f"{USAGE} — {exc}")
        return UNKNOWN
    if args.percent:
        try:
            weekly = reading(live_only=True)
        except Exception as exc:
            weekly = None
            print(f"gemini usage unknown: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("unknown" if weekly is None else f"{weekly[0]:g} {int(weekly[1])}")
        return UNKNOWN if weekly is None else PROCEED
    try:
        status, line = refresh()
    except Exception as exc:
        status, line = UNKNOWN, f"gemini usage unknown: {type(exc).__name__}: {exc}"
    print(line)
    return status


if __name__ == "__main__":
    sys.exit(main())
