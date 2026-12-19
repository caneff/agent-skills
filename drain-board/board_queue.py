"""Drain all and its queue. A repo `job-run` refuses to start for memory waits in a file under
`~/.cache/drain-board/` (so a board restart keeps it) and is tried again whenever the queue is
advanced. The board never does `job-run`'s memory arithmetic: it reads the refusal."""

import json
import os
import threading
from pathlib import Path

import board_actions
import board_state

MEMORY_REFUSAL = "not enough free memory"  # job-run-admit.sh's refusal, exit 1
# One start at a time: a request thread and the advancing thread.
LOCK = threading.Lock()


def queue_file():
    base = os.environ.get("DRAIN_BOARD_CACHE_DIR") or "~/.cache/drain-board"
    return Path(base).expanduser() / "queue.json"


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


def memory_refused(code, text):
    return code == 409 and MEMORY_REFUSAL in text


def drain_all(rows):
    """Start every eligible repo of `rows` (state rows) in plan order. Returns
    `{started, queued, refused}`: repos started, repos now waiting on memory, and
    `{repo, text}` for a start refused for any other reason."""
    result = {"started": [], "queued": [], "refused": []}
    with LOCK:
        waiting = read()

        def wait_for_memory(path):
            if path not in waiting:
                waiting.append(path)
            result["queued"].append(path)

        full = False
        for path in board_state.drain_all_plan(rows):
            if full:  # job-run said no for memory: the rest wait, in order, untried
                wait_for_memory(path)
                continue
            code, text = board_actions.start_drain(path)
            if code == 200:
                if path in waiting:
                    waiting.remove(path)
                result["started"].append(path)
            elif memory_refused(code, text):
                full = True
                wait_for_memory(path)
            else:
                result["refused"].append({"repo": path, "text": text})
        write(waiting)
    return result


def advance():
    """Try the queued repos in order. One `job-run` accepts and the next is tried; one it
    refuses for memory, or a job-run that could not be run or did not answer, stops the
    pass with the rest kept; any other refusal (a drain already live there, a repo no
    longer listed) drops that repo. Returns the repos started."""
    started = []
    with LOCK:
        waiting = read()
        if not waiting:
            return started
        keep = list(waiting)
        for path in waiting:
            code, text = board_actions.start_drain(path)
            if memory_refused(code, text) or code in (502, 503, 504):
                break
            keep.remove(path)
            if code == 200:
                started.append(path)
        write(keep)
    return started
