#!/usr/bin/env python3
"""Gemini usage preflight: may a Gemini run start?

Run before every launch of a review on Gemini quota — the review wave's merge-time
pass (`SKILL.md` § The Gemini pass) and the weekly audit. Reads the usage cache
the status line's `flow/ccstatusline-table/helpers/gemini-usage.py` shows; when
that cache is missing, stale or holds no weekly reading it refreshes it with an
`agy -p /usage` call of its own, which costs no model turn, and writes it back.
Percent used is `1 - remaining_fraction` of the `gemini-weekly` bucket; the
`gemini-5h` bucket is the status line's to show and gates nothing.

One line on stdout, and an exit status the caller branches on:

  0   proceed — usage is under RESERVE_PERCENT (under 100% with `--audit`); a PR's
      line ends with why: `churn <n> >= <threshold>` or `needs-gemini label forced
      it, churn <n> < <threshold>`
  20  capped — usage is at or above RESERVE_PERCENT (100% included, so the
      weekly audit reads the skip), at 100% under `--audit`, or the
      kill-switch file is present; launch nothing, write no duration row
  30  unknown — no fresh, well-formed reading; launch nothing
  40  under the size threshold — a PR pass only; launch nothing

`--base <ref> --tickets <n>...` marks the launch as a PR's gate pass: from the
PR's workspace, the gate sums the added plus deleted lines of `<ref>...HEAD`
in files that are neither Markdown nor tests (what `tests/all.sh` discovers —
`*_test.py`, `*.test.sh`, a mod's `*.test.ts`, `audit.py` — or anything under
a `tests/` directory). Below SIZE_THRESHOLD it answers 40, `under size threshold (<churn>
< <threshold>)`, before any usage read, so a skipped PR costs no `agy` call — unless
any of the clump's tickets carries FORCE_LABEL, which sends it on to the usage
read. The label bypasses the size check only; the kill switch, the reserve
ceiling and the cap still answer 20. With no arguments there is no size check:
the launch has no PR diff to measure.
A `git` or `gh` failure, or a diff that changes no files at all (HEAD is the
base, so this is not the PR's workspace), is 30 `size check failed: ...`,
never a size verdict.

The kill switch is `~/.config/agent-skills/gemini-reviews-off`, any content:
while it exists every check is 20, answered before the size check or any
cache read or `agy` call. Removing the file turns Gemini reviews on.

A live reading that fails raises `agy_session.UsageUnread` naming the case
(launch error, refused launch, timeout, non-zero exit, non-SUCCESS status,
unparseable reply, no weekly bucket, or one with no current reading), for
`reading(live_only=True)` and `live_windows`; `reading()` on the cached path
answers None instead. `--percent` puts the reason on stderr, `--refresh` in its
line.

A missing, stale or malformed weekly reading is 30, never 0: it is not headroom.
That includes a missing `gemini-weekly` bucket, a missing fraction and a
`1970-01-01` reset, except the unused week: a fraction of exactly 1 with that
reset is 0% used (`gemini-usage.py` § docstring), its line `resets on first use`
and its `--percent` reading `0 0`.

RESERVE_PERCENT is the reserve ceiling: every launch stops there, its line
`usage <pct>% at or above reserve ceiling <ceiling>%, resets <when>`, so the
weekly audit of skipped PRs always has quota left. `--audit` marks the audit's
own launch and lifts the ceiling to the 100% cap; it takes no size check, since
the audit reviews merged PRs, not one PR's workspace. FORCE_LABEL never lifts it.

`--refresh` is the timer's call (`flow/systemd/gemini-usage-refresh.timer`, every
15 minutes): it reads `agy -p /usage` live, writes the cache and exits, 0 refreshed
or 30 with the reason. It ignores the kill switch (a reading is not a launch), so
the status cell stays fed while reviews are off, and this file stays the cache's
only writer.

No launch without a login (`common/agy_session.py`): when
`~/.gemini/antigravity-cli/antigravity-oauth-token` holds no refresh token nothing
starts `agy`, and a 30 whose reading is missing says `agy not logged in: ...` in
place of "gemini usage unknown".

`--percent` prints the weekly percentage used and its reset time
(`12.5 1790000000`), or `unknown` with exit 30, and is always 0 or 30. It
ignores the cache and reads live, since a cached reading can be 30 minutes
old and a pass is shorter than that. It also ignores the kill switch: a reading
is not a launch. A pass takes it just before the run and just after, and both
go into the pass's record for `review_ledger.py` (#1269). The reset time names
the window, so two readings of different windows are never subtracted.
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

# A PR pass runs only on this much churn (basis: the 2026-10-03 yield-by-PR-size
# note in docs/research/), unless FORCE_LABEL forces it.
SIZE_THRESHOLD = 300
# Launches stop here so the weekly audit keeps the rest of the window;
# `--audit` lifts it.
RESERVE_PERCENT = 70
FORCE_LABEL = "needs-gemini"
# A healthy `agy -p /usage` takes about 2s; a loaded box gets room, since a spurious timeout
# skips a pass.
AGY_TIMEOUT = 30

PROCEED, CAPPED, UNKNOWN, SMALL = 0, 20, 30, 40


class Verdict(NamedTuple):
    """The gate's answer: its exit status, its line, and for a stop the skip reason a ledger row
    carries (`ablation`, `ceiling`, `size` or `unmeasured`; None to proceed)."""

    status: int
    line: str
    reason: str | None = None


def kill_switch() -> Path:
    return Path.home() / ".config/agent-skills/gemini-reviews-off"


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


def is_counted(path: str) -> bool:
    """A path whose churn counts toward the size check: not Markdown, and not a file
    `tests/all.sh` discovers as a suite or keeps under a `tests/` directory."""
    name = path.rsplit("/", 1)[-1]
    if name.endswith((".md", "_test.py", ".test.sh", ".test.ts")) or name == "audit.py":
        return False
    return not (path.startswith("tests/") or "/tests/" in path)


class SizeCheckError(Exception):
    """The size check could not measure the PR; the gate answers 30 with this message."""


def run_cmd(argv: list[str]) -> str:
    """`argv` (a `git` or `gh` command line) run through `shellcmd`: its stdout, or
    SizeCheckError carrying the command and its own stderr. Imported here, not at the top: only
    the size check runs a command, and `--percent` stays a file that runs on its own."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
    import shellcmd

    tool = {"git": shellcmd.git, "gh": shellcmd.gh}[argv[0]]
    try:
        return tool(argv[1:]).stdout
    except shellcmd.CmdError as exc:
        cmd = " ".join(argv)
        raise SizeCheckError(f"`{cmd}`: {str(exc).removeprefix(cmd + ': ')}") from None


def churn(base: str) -> int:
    """Added plus deleted lines of counted files in `base...HEAD`, in the current directory.
    A binary file's `-` counts carry no lines to review and count as 0. A diff with no
    files at all is not a small PR — HEAD is the base, so this is not the PR's
    workspace — and raises SizeCheckError."""
    out = run_cmd(["git", "diff", "--numstat", "-z", f"{base}...HEAD"])
    if not out:
        raise SizeCheckError(
            f"{base}...HEAD changes no files — run from the PR's workspace"
        )
    total = 0
    fields = out.split("\0")
    i = 0
    while i < len(fields) - 1:
        added, deleted, path = fields[i].split("\t")
        i += 1
        if not path:  # a rename: `added\tdeleted\t\0src\0dst\0`
            path = fields[i + 1]
            i += 2
        if is_counted(path) and added != "-":
            total += int(added) + int(deleted)
    return total


def forced(tickets: list[str]) -> bool:
    for n in tickets:
        out = run_cmd(["gh", "issue", "view", n, "--json", "labels"])
        if any(label["name"] == FORCE_LABEL for label in json.loads(out)["labels"]):
            return True
    return False


def check(
    base: str | None = None, tickets: list[str] = (), audit: bool = False
) -> Verdict:
    """`base` and the clump's `tickets` mark a PR's gate pass; without `base`, no size check.
    `audit` lifts the reserve ceiling to the cap."""
    switch = kill_switch()
    if switch.exists():
        return Verdict(
            CAPPED,
            f"gemini reviews off by Chris's ruling ({switch}) — remove the file to re-enable",
            "ablation",
        )
    why = None
    if base is not None:
        try:
            lines = churn(base)
            if lines >= SIZE_THRESHOLD:
                why = f"churn {lines} >= {SIZE_THRESHOLD}"
            elif forced(tickets):
                why = f"{FORCE_LABEL} label forced it, churn {lines} < {SIZE_THRESHOLD}"
            else:
                return Verdict(
                    SMALL, f"under size threshold ({lines} < {SIZE_THRESHOLD})", "size"
                )
        except (
            SizeCheckError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:  # a missing tool, unreadable output
            return Verdict(UNKNOWN, f"size check failed: {exc}", "unmeasured")
    weekly = reading()
    if weekly is None:
        return Verdict(
            UNKNOWN,
            agy_session().login_problem()
            or "gemini usage unknown: no fresh weekly reading in the usage cache and `agy -p /usage` gave none",
            "unmeasured",
        )
    pct, resets = weekly
    when = (
        "on first use"
        if resets == load_helper().UNUSED_RESET
        else time.strftime("%Y-%m-%d %H:%M", time.localtime(resets))
    )
    if pct >= RESERVE_PERCENT and not audit:
        # The cap included: the audit reads `ceiling` skips only, so a PR gated at 100% must read as one.
        return Verdict(
            CAPPED,
            f"usage {pct:g}% at or above reserve ceiling {RESERVE_PERCENT}%, resets {when}",
            "ceiling",
        )
    if pct >= 100:
        return Verdict(
            CAPPED, f"gemini usage {pct:g}% — capped, resets {when}", "ceiling"
        )
    return Verdict(
        PROCEED,
        f"gemini usage {pct:g}% — ok, resets {when}" + (f"; {why}" if why else ""),
    )


def refresh() -> Verdict:
    """Read `agy -p /usage` live and write the cache: the status cell's only feed besides a gate
    run. It checks no kill switch (a reading is not a launch) and starts nothing without a login."""
    problem = agy_session().login_problem()
    if problem:
        return Verdict(UNKNOWN, problem, "unmeasured")
    helper = load_helper()
    now = time.time()
    try:
        buckets, _ = fetch_weekly(helper, now)
    except agy_session().UsageUnread as exc:
        return Verdict(
            UNKNOWN,
            f"gemini usage unknown: no fresh weekly reading: {exc}",
            "unmeasured",
        )
    write_cache(helper.CACHE_PATH, buckets, now)
    try:  # write_cache swallows a failed write, and an older cache would read as fresh
        written = json.loads(helper.CACHE_PATH.read_text())["fetchedAt"] == now
    except (OSError, ValueError, KeyError, TypeError):
        written = False
    if not written:
        return Verdict(
            UNKNOWN,
            f"gemini usage unknown: the cache {helper.CACHE_PATH} was not written",
            "unmeasured",
        )
    return Verdict(PROCEED, "gemini usage cache refreshed")


USAGE = "usage: gemini-usage-gate.py [--percent | --refresh | --audit | --base <ref> --tickets <n>...]"
# The flag sets one invocation may carry: no flags is a launch with no PR to measure.
MODES = (set(), {"percent"}, {"refresh"}, {"audit"}, {"base", "tickets"})


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


class Once(argparse.Action):
    """Store the value, refusing a repeated flag: argparse would keep only the last, so a clump built
    one `--tickets` at a time would lose every ticket but one, and its labels with it."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) not in (None, False):
            parser.error(f"{option_string} given twice")
        setattr(namespace, self.dest, True if self.nargs == 0 else values)


def ticket(text: str) -> str:
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"not a ticket number: {text!r}")
    return text


def parse(argv: list[str]) -> argparse.Namespace:
    """The arguments in any flag order, or UsageError. No `--help` and no abbreviations: argparse's
    own exit 0 for help would read as proceed, and its exit 2 for an error is no status a caller has
    a rule for, so `main` maps every refusal to 30."""
    p = Parser(add_help=False, allow_abbrev=False)
    for flag in ("percent", "refresh", "audit"):
        p.add_argument(f"--{flag}", action=Once, nargs=0, default=False)
    p.add_argument("--base", action=Once)
    p.add_argument("--tickets", action=Once, nargs="+", type=ticket)
    args = p.parse_args(argv)
    given = {k for k, v in vars(args).items() if v not in (None, False)}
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
    if args.refresh:
        try:
            status, line, _ = refresh()
        except Exception as exc:
            status, line = UNKNOWN, f"gemini usage unknown: {type(exc).__name__}: {exc}"
        print(line)
        return status
    try:
        status, line, _ = check(args.base, args.tickets or [], args.audit)
    except Exception as exc:
        status, line = UNKNOWN, f"gemini usage unknown: {type(exc).__name__}: {exc}"
    print(line)
    return status


if __name__ == "__main__":
    sys.exit(main())
