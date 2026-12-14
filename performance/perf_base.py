"""What every performance lens shares: the failures, the load ceiling and the
row a lens emits when it did not run."""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib
import shellcmd  # noqa: F401  (perf_timing takes it from here)

# The one home of the load ceiling: flow/claude/MACHINE-LOAD.md's limit.
MAX_LOAD = 24.0


class DurationsFailed(RuntimeError):
    """The recording could not be read, or is not a measurement of this run."""


class LoadTooHigh(RuntimeError):
    """The box was busier than the limit, so timings above it are not reported."""


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_load(load):
    """Return `load`, or raise `LoadTooHigh` when it is above `MAX_LOAD`."""
    if load > MAX_LOAD:
        raise LoadTooHigh(f"load {load:.1f} is above the limit {MAX_LOAD:g}")
    return load


def lens_not_run(lens, why, file=""):
    """The one row a lens emits when it produced no timing or read."""
    return auditlib.finding(
        "unsure",
        file,
        1,
        "lens-not-run",
        f"{lens}: not run: {why}",
        lens=lens,
        why=why,
    )
