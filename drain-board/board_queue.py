"""Drain all and its queue. A repo `job-run` refuses to start for memory waits in a file under
`~/.cache/drain-board/` (so a board restart keeps it) and is tried again whenever the queue is
advanced. The board never does `job-run`'s memory arithmetic: it reads the refusal."""

import json
import os
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import board_actions
import board_sources
import board_state

MEMORY_REFUSAL = "not enough free memory"  # job-run-admit.sh's refusal, exit 1
# One start at a time: a request thread and the advancing thread.
LOCK = threading.Lock()


def queue_file():
    base = os.environ.get("DRAIN_BOARD_CACHE_DIR") or "~/.cache/drain-board"
    return Path(base).expanduser() / "queue.json"


HOLD_FALLBACK_SECONDS = 300  # a rate limit whose reset GitHub did not say
HOLD_MINIMUM_SECONDS = 5  # so the hold's end is always a change the queue loop sees


def hold_file():
    return queue_file().with_name("hold.json")


class QueueUnreadable(Exception):
    """The queue file exists and cannot be read as a list of paths. Nothing overwrites
    it: the message names the file, for Chris to repair or remove."""


def read():
    """The queued repo paths, first to start first; empty when there is no queue file.
    Raises `QueueUnreadable` for a file that exists and does not read as a list of paths,
    so a write never replaces a queue it could not read."""
    path = queue_file()
    try:
        queued = json.loads(path.read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise QueueUnreadable(f"cannot read the Drain all queue {path}: {err}") from err
    if not (isinstance(queued, list) and all(isinstance(p, str) for p in queued)):
        raise QueueUnreadable(f"the Drain all queue {path} is not a list of paths")
    return queued


def peek():
    """`read()` for the page's view: an unreadable queue shows as none queued, and the
    next Drain all or advance names it."""
    try:
        return read()
    except QueueUnreadable:
        return []


def write(queued):
    path = queue_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(queued))
    scratch.replace(path)


def read_hold():
    """`{reason, until}` of the rate-limit hold, or None when there is none or it has
    passed. Raises `QueueUnreadable` for a file that exists and does not read as one: a
    hold that cannot be read is not a lifted hold."""
    path = hold_file()
    try:
        held = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        raise QueueUnreadable(f"cannot read the Drain all hold {path}: {err}") from err
    if not (
        isinstance(held, dict)
        and isinstance(held.get("reason"), str)
        and isinstance(held.get("until"), int | float)
    ):
        raise QueueUnreadable(f"the Drain all hold {path} is not a reason and a time")
    return held if held["until"] > time.time() else None


def held():
    """The hold's reason for the page, or None; an unreadable hold file shows its own
    message there, since it stops Drain all and advance until repaired."""
    try:
        hold = read_hold()
    except QueueUnreadable as err:
        return str(err)
    return hold["reason"] if hold else None


def set_hold(text):
    """Stop trying repos until GitHub's rate limit lifts, which `gh api -i user` says
    (`board_sources.rate_limit_reset`). Returns the reason shown on the board."""
    now = time.time()
    reset = board_sources.rate_limit_reset()
    known = reset is not None
    until = max(
        reset if known else now + HOLD_FALLBACK_SECONDS, now + HOLD_MINIMUM_SECONDS
    )
    at = datetime.fromtimestamp(until, UTC).strftime("%H:%M:%SZ")
    when = f"until {at}" if known else f"until {at} (no reset time read from GitHub)"
    reason = f"GitHub rate limit, no drain starts {when}: {text[:200]}"
    path = hold_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps({"reason": reason, "until": until}))
    scratch.replace(path)
    return reason


def memory_refused(code, text):
    return code == 409 and MEMORY_REFUSAL in text


def drain_all(rows):
    """Start every eligible repo of `rows` (state rows) in plan order. Returns
    `{started, queued, refused, held}`: repos started, repos now waiting (on memory or a
    GitHub rate limit), `{repo, text}` for a start refused for any other reason, and the
    rate-limit hold's reason or None. A repo counts as started once its drain is past its
    first GitHub read; one GitHub refuses stops the pass there."""
    result = {"started": [], "queued": [], "refused": [], "held": None}
    with LOCK:
        waiting = read()
        hold = read_hold()
        result["held"] = hold["reason"] if hold else None

        def wait_in_queue(path):
            if path not in waiting:
                waiting.append(path)
            result["queued"].append(path)

        stopped = hold is not None
        for path in board_state.drain_all_plan(rows):
            if (
                stopped
            ):  # job-run said no for memory or GitHub for quota: the rest wait, untried
                wait_in_queue(path)
                continue
            code, text = board_actions.start_drain(path)
            if code == 200:
                if path in waiting:
                    waiting.remove(path)
                result["started"].append(path)
            elif memory_refused(code, text):
                stopped = True
                wait_in_queue(path)
            elif code == 429:
                stopped = True
                result["held"] = set_hold(text)
                wait_in_queue(path)
            else:
                result["refused"].append({"repo": path, "text": text})
        write(waiting)
    return result


def advance():
    """Try the queued repos in order. One `job-run` accepts and the next is tried; one it
    refuses for memory, or a job-run that could not be run or did not answer, stops the
    pass with the rest kept; so does a drain GitHub's rate limit refused, which also holds
    the queue until the limit's reset time; any other refusal (a drain already live there,
    a repo no longer listed) drops that repo. Returns the repos started."""
    started = []
    with LOCK:
        waiting = read()
        if not waiting or read_hold():
            return started
        keep = list(waiting)
        for path in waiting:
            code, text = board_actions.start_drain(path)
            if memory_refused(code, text) or code in (502, 503, 504):
                break
            if code == 429:
                set_hold(text)
                break
            keep.remove(path)
            if code == 200:
                started.append(path)
        write(keep)
    return started
