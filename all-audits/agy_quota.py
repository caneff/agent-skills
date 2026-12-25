"""An `agy` sweep waits out the Gemini quota instead of failing on it.

`QuotaPacer.wait` runs before every `agy` start; one lock covers its usage read
and its sleep, so no other audit starts while the sweep is paused. With no
reading naming a reset, a stopped run is retried after `STOP_BACKOFF` seconds.
A failed read is never taken as quota left or out: the audit starts.
"""

import importlib.util
import os
import threading
import time
from pathlib import Path

LOW_PERCENT = 25
MAX_WAIT = 6 * 3600
MAX_REPEATS = 2
RESET_MARGIN = 5
STOP_BACKOFF = 1800
NAP = 60  # seconds: the longest single sleep, so a suspended box wakes on time

GATE = Path(__file__).resolve().parent.parent / "implement" / "gemini-usage-gate.py"


def live_windows():
    """(weekly, five-hour), each (percent used, reset epoch); five-hour is None
    with no reading. Raises with no weekly one."""
    spec = importlib.util.spec_from_file_location("gemini_gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate.live_windows()


def stop_backoff():
    raw = os.environ.get("SWEEP_AGY_QUOTA_BACKOFF", str(STOP_BACKOFF))
    try:
        seconds = float(raw)
    except ValueError:
        seconds = -1
    if seconds < 0:
        raise SystemExit(f"SWEEP_AGY_QUOTA_BACKOFF={raw!r} is not a number of seconds")
    return seconds


def _at(epoch):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


class QuotaPacer:
    def __init__(self, read=live_windows, clock=time.time, sleep=time.sleep, say=print):
        self.read, self.clock, self.sleep, self.say = read, clock, sleep, say
        self._lock = threading.Lock()
        self._waiting = set()
        self._stopped = False

    def expect(self, names):
        """The audits not yet started, for the pause line's count."""
        with self._lock:
            self._waiting = set(names)

    def stopped(self):
        """An `agy` run just stopped on quota: the next `wait` holds past the reset."""
        self._stopped = True

    def wait(self, name):
        """Block until `name` may start; None then, or why the sweep ends: the weekly
        window is out past `MAX_WAIT`."""
        with self._lock:
            paused = False
            while True:
                held, self._stopped = self._stopped, False
                now = self.clock()
                try:
                    weekly, five = self.read()
                except Exception as exc:
                    self.say(
                        f"agy usage read failed ({type(exc).__name__}: {exc});"
                        f" starting {name}" + (" after a hold" if held else "")
                    )
                    if not held:
                        break
                    weekly = five = None
                left = len(self._waiting | {name})
                if weekly and weekly[0] >= 100:
                    if weekly[1] - now > MAX_WAIT:
                        return (
                            f"agy weekly quota is out, resets {_at(weekly[1])}"
                            f" (more than {MAX_WAIT // 3600}h away)"
                        )
                    target, why = weekly[1] + RESET_MARGIN, "weekly quota is out"
                elif five is not None and 100 - five[0] < LOW_PERCENT:
                    target = five[1] + RESET_MARGIN
                    why = f"{100 - five[0]:g}% of the 5-hour quota left"
                elif held:
                    target = now + stop_backoff()
                    why = "an audit stopped on quota and no reading names a reset"
                else:
                    if weekly and five is None:
                        self.say(f"agy 5-hour reading missing; starting {name}")
                    break
                paused = True
                self.say(
                    f"agy paused: {why}, resumes {_at(target)};"
                    f" {left} audits still to run"
                )
                self._sleep_until(target)
            if paused:
                self.say("agy resumed")
            self._waiting.discard(name)
            return None

    def _sleep_until(self, target):
        while (rest := target - self.clock()) > 0:
            self.sleep(min(rest, NAP))
