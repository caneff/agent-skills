#!/usr/bin/env python3
"""The time budget (#2071): a full seam run fails when it takes more than the
budget in `tests/time-budget.json`, the time measured on this box plus 25%.

    check-time-budget.py --jobs <k> --wall <seconds>
        --load-start <load> --load-end <load> [--budget-file <path>]

`--wall` is the timing to judge. `--jobs` is the `TESTS_JOBS` the run used:
wall time depends on it, so the budget is applied only to a run at the job
count it was measured at. A run at another count is not judged, and the line
says so (exit 0, `NOT JUDGED`).

`--load-start` and `--load-end` are the box's 1-minute load average when the
run began and when it ended. On a shared box another agent's load slows the
seam without any change to it, so a run is judged only when both are under
the budget file's `load_threshold` (Chris's ruling on #2071, 2026-11-28).
Otherwise it is not judged, and the line starts `NOT JUDGED: load <x>`. The
nightly backstop counts the nights in a row that were not judged, so a check
that never gets to judge is visible.

Exit 0: within budget, or not judged for the reason printed. Exit 1: over
budget, or a timing, the budget file or the job count that could not be read.
A timing that could not be read is never a pass (defect class 1)."""

import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_BUDGET = Path(__file__).resolve().parent / "time-budget.json"
FIELDS = (
    "measured_seconds",
    "measured_date",
    "box",
    "tests_jobs",
    "budget_seconds",
    "load_threshold",
)


class Unreadable(Exception):
    pass


def number(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Unreadable(f"{what} is not a number: {value!r}")
    if not math.isfinite(value) or value <= 0:
        raise Unreadable(f"{what} is not a positive finite number: {value!r}")
    return float(value)


def load_average(text, what):
    """A load average from the command line: finite and not negative. An idle
    box reads 0.00, so zero is a load, unlike a timing."""
    try:
        value = float(text)
    except ValueError as e:
        raise Unreadable(f"{what} is not a number: {text!r}") from e
    if not math.isfinite(value) or value < 0:
        raise Unreadable(f"{what} is not a finite load average: {text!r}")
    return value


def load_budget(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError) as e:
        raise Unreadable(f"budget file {path} unreadable: {e}") from e
    if not isinstance(data, dict):
        raise Unreadable(f"budget file {path} is not a JSON object")
    missing = [f for f in FIELDS if f not in data]
    if missing:
        raise Unreadable(f"budget file {path} lacks: {', '.join(missing)}")
    number(data["measured_seconds"], "measured_seconds")
    number(data["budget_seconds"], "budget_seconds")
    number(data["tests_jobs"], "tests_jobs")
    number(data["load_threshold"], "load_threshold")
    return data


def judge(budget, wall, jobs, load_start, load_end):
    """Return (exit_code, message)."""
    wall = number(wall, "timing")
    jobs = number(jobs, "--jobs")
    b = budget["budget_seconds"]
    if jobs != budget["tests_jobs"]:
        return 0, (
            f"NOT JUDGED: run at TESTS_JOBS={jobs:g}, budget measured at "
            f"TESTS_JOBS={budget['tests_jobs']:g} ({wall:.1f}s not compared with {b:.1f}s)"
        )
    limit = budget["load_threshold"]
    for load, when in ((load_start, "start"), (load_end, "end")):
        if load >= limit:
            return 0, (
                f"NOT JUDGED: load {load:g} at {when} (loads {load_start:g} and "
                f"{load_end:g}; judged only under {limit:g}; {wall:.1f}s not "
                f"compared with {b:.1f}s)"
            )
    if wall > b:
        return (
            1,
            f"OVER BUDGET: {wall:.1f}s exceeds the {b:.1f}s budget (measured {budget['measured_seconds']:.1f}s on {budget['measured_date']})",
        )
    return 0, f"within budget: {wall:.1f}s <= {b:.1f}s"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--jobs", required=True)
    p.add_argument("--wall", required=True)
    p.add_argument("--load-start", required=True)
    p.add_argument("--load-end", required=True)
    p.add_argument("--budget-file", default=str(DEFAULT_BUDGET))
    a = p.parse_args(argv)
    try:
        budget = load_budget(a.budget_file)
        try:
            wall = float(a.wall)
            jobs = float(a.jobs)
        except ValueError as e:
            raise Unreadable(f"timing or --jobs not a number: {e}") from e
        load_start = load_average(a.load_start, "--load-start")
        load_end = load_average(a.load_end, "--load-end")
        code, msg = judge(budget, wall, jobs, load_start, load_end)
    except Unreadable as e:
        print(f"UNREADABLE: {e}", file=sys.stderr)
        return 1
    print(msg, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
