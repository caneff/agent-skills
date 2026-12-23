"""An `agy` sweep waits out the Gemini quota instead of failing on it (#3199).

`QuotaPacer.wait` runs before every `agy` start: it reads the live windows
(`implement/gemini-usage-gate.py` `live_windows`, the one reader) and, with the
five-hour window under `LOW_PERCENT` remaining, sleeps until its reset and reads
again. One lock covers the read and the sleep, so while the sweep is paused no
other audit starts, and the usage read is the only `agy` run. Audits already
running are left to finish.

A weekly window that is out is waited on only when it resets within `MAX_WAIT`;
past that `wait` returns the reason the sweep ends with, as a quota refusal
always did. A read that fails is said and never read as quota left or as quota
out: the audit starts.
"""

import importlib.util
import threading
import time
from pathlib import Path

LOW_PERCENT = 25  # percent of the five-hour window that must remain to start an audit
MAX_WAIT = 6 * 3600  # seconds: the longest reset the sweep waits for
MAX_REPEATS = 2  # a quota stop is rerun this many times, then it is the audit's failure
RESET_MARGIN = 5  # seconds past the reset time before the next read
NAP = 60  # seconds: the longest single sleep, so a suspended box wakes on time

GATE = Path(__file__).resolve().parent.parent / "implement" / "gemini-usage-gate.py"


def live_windows():
    """`live_windows()` of the usage gate: (weekly, five-hour), each (percent used,
    reset epoch) and the five-hour one None with no reading; raises on no weekly one."""
    spec = importlib.util.spec_from_file_location("gemini_gate", GATE)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    return gate.live_windows()


def _at(epoch):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))


class QuotaPacer:
    def __init__(self, read=live_windows, clock=time.time, sleep=time.sleep, say=print):
        self.read, self.clock, self.sleep, self.say = read, clock, sleep, say
        self._lock = threading.Lock()
        self._waiting = set()

    def expect(self, names):
        """The audits not yet started, for the pause line's count."""
        with self._lock:
            self._waiting = set(names)

    def requeue(self, name):
        with self._lock:
            self._waiting.add(name)

    def wait(self, name):
        """Block until `name` may start; None then, or why the sweep ends: the weekly
        window is out past `MAX_WAIT`."""
        with self._lock:
            paused = False
            while True:
                try:
                    weekly, five = self.read()
                except Exception as exc:  # an unread window is neither headroom nor out
                    self.say(
                        f"agy usage read failed ({type(exc).__name__}: {exc}); starting {name}"
                    )
                    break
                now = self.clock()
                left = len(self._waiting | {name})
                if 100 - weekly[0] <= 0:
                    if weekly[1] - now > MAX_WAIT:
                        return (
                            f"agy weekly quota is out, resets {_at(weekly[1])}"
                            f" (more than {MAX_WAIT // 3600}h away)"
                        )
                    target, why = weekly[1], "weekly quota is out"
                elif five is not None and 100 - five[0] < LOW_PERCENT:
                    target, why = (
                        five[1],
                        f"{100 - five[0]:g}% of the 5-hour quota left",
                    )
                else:
                    break
                paused = True
                self.say(
                    f"agy paused: {why}, resets {_at(target)}; {left} audits still to run"
                )
                self._sleep_until(target + RESET_MARGIN)
            if paused:
                self.say("agy resumed")
            self._waiting.discard(name)
            return None

    def _sleep_until(self, target):
        while (rest := target - self.clock()) > 0:
            self.sleep(min(rest, NAP))
