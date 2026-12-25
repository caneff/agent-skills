"""Triage all: the board's queue of repos with tickets to triage, opened one session at a
time so Chris is asked about one repo at once. The next opens when the current session's
agent leaves herdr's agent list, or when Chris presses Next. The queue lives in the
server's memory: a restart forgets it."""

import threading
import time
from typing import NamedTuple

import board_actions
import board_sources


class Repo(NamedTuple):
    name: str
    path: str
    total: int


class TriageQueue:
    def __init__(self, cache, poll_seconds=3.0):
        self.cache = cache
        self.poll_seconds = poll_seconds
        self.pending = []
        self.current = None
        self.message = ""
        self.version = 0
        self.lock = threading.RLock()
        self.watcher = None

    def view(self):
        return {
            "current": self.current and self.current._asdict(),
            "pending": [r._asdict() for r in self.pending],
            "message": self.message,
        }

    def _changed(self):
        self.version += 1

    def _queued(self):
        rows, unread = [], []
        for name, path in board_sources.active_repos():
            counts = self.cache.get(str(path))
            if counts is None:
                unread.append(name)
            elif counts["triage"]["total"] > 0:
                rows.append(Repo(name, str(path), counts["triage"]["total"]))
        return sorted(rows, key=lambda r: (-r.total, r.name)), unread

    def _open_next(self):
        self.current = None
        result = (200, "nothing left to triage")
        while self.pending:
            item = self.pending.pop(0)
            result = board_actions.start_triage(item.path)
            if result[0] == 200:
                self.current = item
                self.message = ""
                break
            self.message = f"{item.name}: {result[1]}"
        else:
            if result[0] == 200:
                self.message = ""
        self._changed()
        return result

    def _opened(self):
        return (
            200,
            f"started /triage in {self.current.name}; {len(self.pending)} more queued",
        )

    def start_all(self):
        with self.lock:
            if self.current or self.pending:
                return 409, "Triage all is already running"
            self.pending, unread = self._queued()
            if not self.pending:
                self.message = (
                    f"ticket counts not read yet for {', '.join(unread)}; try again shortly"
                    if unread
                    else "no repo has tickets to triage"
                )
                self._changed()
                return 200, self.message
            code, text = self._open_next()
            if self.current:
                self._watch()
                return self._opened()
            return code, text

    def next(self):
        """Open exactly the next repo; the current session is left open for Chris."""
        with self.lock:
            if not (self.current or self.pending):
                return 409, "Triage all is not running"
            code, text = self._open_next()
            if self.current:
                return self._opened()
            return code, text if code != 200 else "Triage all finished"

    def poll(self):
        with self.lock:
            if not self.current:
                return
            try:
                agents = board_actions.herdr("agent", "list")["agents"]
            except (RuntimeError, KeyError, TypeError):
                return
            if board_actions.triage_agent(self.current.path) in {
                a.get("name") for a in agents
            }:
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
