"""Triage all: the board's queue of repos with tickets to triage, opened one session at a
time so Chris is asked about one repo at once. The first opens through the Triage button's
path (`board_actions.start_triage`); the next opens when the current session's agent leaves
herdr's agent list, or when Chris presses Next. A queue lives in the server's memory: a
restart forgets it."""

import threading
import time
from pathlib import Path

import board_actions
import board_sources


def agent_name(path):
    return f"triage-{Path(path).name}"


class TriageQueue:
    def __init__(self, cache, poll_seconds=3.0):
        self.cache = cache
        self.poll_seconds = poll_seconds
        self.pending = []  # [(name, path, total)] not yet opened, in order
        self.current = None  # (name, path, total) of the open session, or None
        self.message = ""  # the last thing that went wrong or finished, for the page
        self.version = 0  # bumped on every change, so the event stream notices
        self.lock = threading.RLock()
        self.watcher = None

    def view(self):
        cur = self.current
        return {
            "current": cur and {"name": cur[0], "path": cur[1], "total": cur[2]},
            "pending": [{"name": n, "path": p, "total": t} for n, p, t in self.pending],
            "message": self.message,
        }

    def _changed(self):
        self.version += 1

    def _queued(self):
        """Repos of the board with a triage count above zero, largest first (ties by name).
        A repo whose counts have not arrived is not queued: no count is not a count."""
        rows = []
        for name, path in board_sources.active_repos():
            counts = self.cache.get(str(path))
            total = counts["triage"]["total"] if counts else 0
            if total > 0:
                rows.append((name, str(path), total))
        return sorted(rows, key=lambda r: (-r[2], r[0]))

    def _open_next(self):
        """Open the front of the queue; a repo that fails to open is dropped with its error
        in `message`. Returns the last `(code, text)`; leaves `current` None when nothing opened."""
        self.current = None
        result = (200, "nothing left to triage")
        while self.pending:
            item = self.pending.pop(0)
            result = board_actions.start_triage(item[1])
            if result[0] == 200:
                self.current = item
                self.message = ""
                break
            self.message = f"{item[0]}: {result[1]}"
        else:
            if result[0] == 200:
                self.message = ""
        self._changed()
        return result

    def start_all(self):
        with self.lock:
            if self.current or self.pending:
                return 409, "Triage all is already running"
            self.pending = self._queued()
            if not self.pending:
                self.message = "no repo has tickets to triage"
                self._changed()
                return 200, self.message
            code, text = self._open_next()
            if self.current:
                self._watch()
                return (
                    200,
                    f"started /triage in {self.current[0]}; {len(self.pending)} more queued",
                )
            return code, text

    def next(self):
        """Open exactly the next repo; the current session is left open for Chris."""
        with self.lock:
            if not (self.current or self.pending):
                return 409, "Triage all is not running"
            code, text = self._open_next()
            if self.current:
                return (
                    200,
                    f"started /triage in {self.current[0]}; {len(self.pending)} more queued",
                )
            return code, text if code != 200 else "Triage all finished"

    def poll(self):
        """Advance when the current session's agent is gone from herdr's list. A list that
        cannot be read advances nothing."""
        with self.lock:
            if not self.current:
                return
            try:
                agents = board_actions.herdr("agent", "list")["agents"]
            except (RuntimeError, KeyError, TypeError):
                return
            if agent_name(self.current[1]) in {a.get("name") for a in agents}:
                return
            self._open_next()

    def _watch(self):
        if self.watcher and self.watcher.is_alive():
            return

        def loop():
            while self.current:
                time.sleep(self.poll_seconds)
                self.poll()

        self.watcher = threading.Thread(target=loop, daemon=True)
        self.watcher.start()
