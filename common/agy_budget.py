"""The weekly-quota guard of one `agy` session (`agy_session.run(budget=...)`).

Spend: with a `Budget`, the weekly reading is taken every `every` seconds while the session runs
and once more after it. Spend is the rise in percent used since `before`; a reading of a new
window adds that window's whole use to what was already spent. The reading is the account's, so
other Gemini use during the session counts as this run's spend. Over `points`, the session's
process group is killed and `OverBudget` raised. The weekly figure is not monotonic: inside one
window a reading below the highest seen is stale, not failed, and the highest stays the spend. A
failed reading (none or an exception) never counts as under budget: LOST_READINGS of them in a
row kill the session and raise `Unmetered`. Fewer in a row leave the session running until the
next one. The refusal names each failed reading's case and values: the exception or "no reading".
Each reading while the session runs prints one `heartbeat:` line to stdout (elapsed/limit, points
spent of budget, a failed reading's reason); the points lag, as usage posts in lumps late.
After the session ends, one good reading is required, retried up to LOST_READINGS times, so a run
that cannot be shown under budget is refused however far it got.
"""

from __future__ import annotations

import contextlib
import os
import signal
import threading
import time
from collections.abc import Callable

from agy_session import Refused

OVER_BUDGET, UNMETERED = 40, 50
LOST_READINGS = 3
# Reset times closer than this name one weekly window; a real reset moves it by days.
SAME_WINDOW_SECONDS = 3600


class OverBudget(Refused):
    pass


class Unmetered(Refused):
    pass


class Budget:
    """`points` of the weekly window one session may spend. `before` is the (percent used, reset
    epoch) read before it; `read` returns the same, live, or None. `spent` and `after` are those
    of the last good reading, None before one. A `read` that raises is a failed reading too,
    and its message is the reason the refusal gives."""

    def __init__(
        self,
        points: float,
        before: tuple[float, float],
        read: Callable[[], tuple[float, float] | None],
        every: float,
    ):
        self.points, self.read, self.every = points, read, every
        self.spent, self.after, self.breach = None, None, None
        self._base, self._window = before
        self._used, self._carried = self._base, 0.0
        self._why = []  # the reasons of the failed readings in a row

    def take(self) -> Refused | None:
        """One reading: the refusal it brings, or None."""
        why = "no reading"
        try:
            now = self.read()
        except (
            Exception
        ) as exc:  # an unread reading is a failed one, whatever stopped it
            now, why = None, f"{type(exc).__name__}: {exc}"
        if now is not None:
            used, resets = now
            if abs(resets - self._window) >= SAME_WINDOW_SECONDS:
                self._carried, self._base, self._used = self.spent or 0.0, 0.0, 0.0
                self._window = resets
            # stale: the figure is not monotonic, so keep the highest
            if used < self._used:
                used = self._used
                now = (used, resets)
        if now is None:
            self._why.append(why)
            if len(self._why) < LOST_READINGS:
                return None
            last = (
                "no good one since the run began"
                if self.spent is None
                else f"spent {self.spent:g} points at the last good one"
            )
            return Unmetered(
                f"{LOST_READINGS} weekly readings in a row failed, so the run cannot be "
                f"shown under budget and is refused: {last}, budget {self.points:g}; "
                f"the failed readings: {'; '.join(self._why)}",
                UNMETERED,
            )
        self._why, self._used, self.after = [], used, now
        self.spent = round(self._carried + used - self._base, 4)
        if self.spent <= self.points:
            return None
        return OverBudget(
            f"the run spent {self.spent:g} points of the weekly Gemini quota, over its "
            f"budget of {self.points:g}, and is refused (the reading is account-wide, so other "
            "Gemini use during the run counts)",
            OVER_BUDGET,
        )

    def heartbeat(self, elapsed: float, limit: float) -> str:
        """The line one reading prints (the module docstring says why its points lag)."""
        spent = "no good reading yet" if self.spent is None else f"{self.spent:g}"
        line = (
            f"heartbeat: {elapsed:.0f}s/{limit:g}s, {spent} points of {self.points:g} "
            "(points lag: usage posts minutes late, so this shows liveness, not progress)"
        )
        if self._why:
            line += f"; reading failed: {self._why[-1]}"
        return line

    def watch(
        self, pid: int, done: threading.Event, limit: float, started: float
    ) -> None:
        """Read until `done`, printing each reading's `heartbeat` against `limit` seconds from
        `started`; on a refusal keep it in `breach` and kill process group `pid`."""
        while not done.wait(self.every):
            self.breach = self.take()
            if not self.breach:
                # best effort: a closed stdout must never stop the readings that guard the budget
                with contextlib.suppress(OSError, ValueError):
                    print(self.heartbeat(time.monotonic() - started, limit), flush=True)
            else:
                with contextlib.suppress(OSError):
                    os.killpg(pid, signal.SIGKILL)
                return

    def settle(self) -> None:
        """The reading after the session: raise unless one shows it within budget."""
        self._why = []
        while True:
            refusal = self.take()
            if refusal:
                raise refusal
            if not self._why:
                return
            time.sleep(min(self.every, 5))
