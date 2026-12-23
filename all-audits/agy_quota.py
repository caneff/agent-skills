"""An `agy` sweep waits out the Gemini quota instead of failing on it (#3199).

`QuotaPacer.wait` runs before every `agy` start: it reads the live windows
(`implement/gemini-usage-gate.py` `live_windows`, the one reader) and, with the
five-hour window under `LOW_PERCENT` remaining, sleeps until its reset and reads
again. One lock covers the read and the sleep, so while the sweep is paused no
other audit starts, and the usage read is the only `agy` run. Audits already
running are left to finish.

A run that `agy` stopped on quota is reported with `stopped()`: the next `wait` then
holds until the exhausted window resets, or `STOP_BACKOFF` seconds when no reading
names one, so the rerun is never at once.

A weekly window that is out is waited on only when it resets within `MAX_WAIT`;
past that `wait` returns the reason the sweep ends with, as a quota refusal
always did. A read that fails is said and never read as quota left or as quota
out: the audit starts.
"""

import importlib.util
import os
import threading
import time
from pathlib import Path

LOW_PERCENT = 25  # percent of the five-hour window that must remain to start an audit
MAX_WAIT = 6 * 3600  # seconds: the longest reset the sweep waits for
MAX_REPEATS = 2  # a quota stop is rerun this many times, then it is the audit's failure
RESET_MARGIN = 5  # seconds past the reset time before the next read
STOP_BACKOFF = (
    1800  # seconds a quota stop holds the sweep when no reading names a reset
)
NAP = 60  # seconds: the longest single sleep, so a suspended box wakes on time

GATE = Path(__file__).resolve().parent.parent / "implement" / "gemini-usage-gate.py"


def live_windows():
    """`live_windows()` of the usage gate: (weekly, five-hour), each (percent used,
    reset epoch) and the five-hour one None with no reading; raises on no weekly one."""
    spec = importlib.util.spec_from_file_location("gemini_gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate.live_windows()


def stop_backoff():
    """`STOP_BACKOFF`, or `SWEEP_AGY_QUOTA_BACKOFF` seconds (0 allowed) when set."""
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
                except Exception as exc:  # an unread window is neither headroom nor out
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
