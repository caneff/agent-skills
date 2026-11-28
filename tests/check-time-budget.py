#!/usr/bin/env python3
"""The time budget (#2071): a full seam run fails when it takes more than the
budget in `tests/time-budget.json`, the time measured on this box plus 25%.

    check-time-budget.py --jobs <k> (--wall <seconds> | --latest-run <dir>)
                         [--budget-file <path>]

`--wall` is the timing to judge. `--latest-run` reads it from the newest
`full` run record with status `pass` in `<dir>/runs.jsonl`
(`tests/run_summary.py` states the record). `--jobs` is the `TESTS_JOBS` the
run used: wall time depends on it, so the budget is applied only to a run at
the job count it was measured at. A run at another count is not judged, and the
line says so (exit 0, `NOT JUDGED`).

Exit 0: within budget, or not judged for the reason printed. Exit 1: over
budget, or a timing, the budget file or the job count that could not be read.
A timing that could not be read is never a pass (defect class 1)."""

import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_BUDGET = Path(__file__).resolve().parent / "time-budget.json"
FIELDS = ("measured_seconds", "measured_date", "box", "tests_jobs", "budget_seconds")


class Unreadable(Exception):
    pass


def number(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Unreadable(f"{what} is not a number: {value!r}")
    if not math.isfinite(value) or value <= 0:
        raise Unreadable(f"{what} is not a positive finite number: {value!r}")
    return float(value)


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
    return data


def latest_wall(run_dir):
    path = Path(run_dir) / "runs.jsonl"
    try:
        lines = path.read_text().splitlines()
    except OSError as e:
        raise Unreadable(f"run records {path} unreadable: {e}") from e
    wall = None
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue  # a damaged line is skipped, as the writer does
        if (
            isinstance(r, dict)
            and r.get("mode") == "full"
            and r.get("status") == "pass"
        ):
            wall = r.get("wall_total")
    if wall is None:
        raise Unreadable(f"no full passing run record in {path}")
    return wall


def judge(budget, wall, jobs):
    """Return (exit_code, message)."""
    wall = number(wall, "timing")
    jobs = number(jobs, "--jobs")
    b = budget["budget_seconds"]
    if jobs != budget["tests_jobs"]:
        return 0, (
            f"NOT JUDGED: run at TESTS_JOBS={jobs:g}, budget measured at "
            f"TESTS_JOBS={budget['tests_jobs']:g} ({wall:.1f}s not compared with {b:.1f}s)"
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
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--wall")
    g.add_argument("--latest-run")
    p.add_argument("--budget-file", default=str(DEFAULT_BUDGET))
    a = p.parse_args(argv)
    try:
        budget = load_budget(a.budget_file)
        raw = a.wall if a.wall is not None else latest_wall(a.latest_run)
        try:
            wall = float(raw)
            jobs = float(a.jobs)
        except (TypeError, ValueError) as e:
            raise Unreadable(f"timing or --jobs not a number: {e}") from e
        code, msg = judge(budget, wall, jobs)
    except Unreadable as e:
        print(f"UNREADABLE: {e}", file=sys.stderr)
        return 1
    print(msg, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
