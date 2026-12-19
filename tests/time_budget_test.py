"""The time budget check (#2071), fed stubbed timings."""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECK = HERE / "check-time-budget.py"
BUDGET = {
    "measured_seconds": 100.0,
    "measured_date": "2026-11-28",
    "box": "testbox",
    "tests_jobs": 4,
    "budget_seconds": 125.0,
    "load_threshold": 8,
}
QUIET = ("--load-start", "1.5", "--load-end", "2.0")


def run(tmp_path, *args, budget=BUDGET, load=QUIET):
    f = tmp_path / "b.json"
    if budget is not None:
        f.write_text(budget if isinstance(budget, str) else json.dumps(budget))
    return subprocess.run(
        [sys.executable, str(CHECK), "--budget-file", str(f), *load, *args],
        capture_output=True,
        text=True,
    )


def test_below_budget_is_green(tmp_path):
    r = run(tmp_path, "--jobs", "4", "--wall", "124.9")
    assert r.returncode == 0 and "within budget" in r.stdout


def test_at_budget_is_green(tmp_path):
    assert run(tmp_path, "--jobs", "4", "--wall", "125").returncode == 0


def test_above_budget_is_red(tmp_path):
    r = run(tmp_path, "--jobs", "4", "--wall", "125.1")
    assert r.returncode == 1 and "OVER BUDGET: 125.1s exceeds the 125.0s" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_other_job_count_is_not_judged_and_says_so(tmp_path):
    r = run(tmp_path, "--jobs", "32", "--wall", "9999")
    assert (
        r.returncode == 0 and "NOT JUDGED" in r.stdout and "TESTS_JOBS=32" in r.stdout
    )


def test_load_at_or_over_the_threshold_at_start_is_not_judged(tmp_path):
    for start in ("8", "16.4"):
        r = run(
            tmp_path,
            "--jobs",
            "4",
            "--wall",
            "9999",
            load=("--load-start", start, "--load-end", "1"),
        )
        assert r.returncode == 0, (start, r.stderr)
        assert r.stdout.startswith(f"NOT JUDGED: load {float(start):g} at start"), (
            r.stdout
        )


def test_load_at_or_over_the_threshold_at_end_is_not_judged(tmp_path):
    r = run(
        tmp_path,
        "--jobs",
        "4",
        "--wall",
        "9999",
        load=("--load-start", "7.9", "--load-end", "20.8"),
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("NOT JUDGED: load 20.8 at end"), r.stdout


def test_load_under_the_threshold_at_both_ends_is_judged(tmp_path):
    r = run(
        tmp_path,
        "--jobs",
        "4",
        "--wall",
        "125.1",
        load=("--load-start", "7.9", "--load-end", "7.99"),
    )
    assert r.returncode == 1 and "OVER BUDGET" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_unreadable_load_fails(tmp_path):
    for load in (
        ("--load-start", "-", "--load-end", "1"),
        ("--load-start", "1", "--load-end", "abc"),
        ("--load-start", "1", "--load-end", "-2"),
    ):
        r = run(tmp_path, "--jobs", "4", "--wall", "10", load=load)
        assert r.returncode == 1 and "UNREADABLE" in r.stderr, load
        assert "Traceback" not in r.stderr, r.stderr


def test_missing_load_argument_fails(tmp_path):
    r = run(tmp_path, "--jobs", "4", "--wall", "10", load=("--load-start", "1"))
    assert r.returncode != 0 and "--load-end" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_unreadable_timing_fails(tmp_path):
    for wall in ("", "abc", "nan", "-3", "0"):
        r = run(tmp_path, "--jobs", "4", "--wall", wall)
        assert r.returncode == 1 and "UNREADABLE" in r.stderr, wall
        assert "Traceback" not in r.stderr, r.stderr


def test_unreadable_job_count_fails(tmp_path):
    r = run(tmp_path, "--jobs", "many", "--wall", "10")
    assert r.returncode == 1 and "UNREADABLE" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_bad_budget_file_fails(tmp_path):
    for budget in (None, "{not json", "[]", {**BUDGET, "budget_seconds": "x"}):
        r = run(tmp_path, "--jobs", "4", "--wall", "1", budget=budget)
        assert r.returncode == 1 and "UNREADABLE" in r.stderr, budget
        assert "Traceback" not in r.stderr, r.stderr
    for field in ("box", "load_threshold"):
        lacking = {k: v for k, v in BUDGET.items() if k != field}
        r = run(tmp_path, "--jobs", "4", "--wall", "1", budget=lacking)
        assert r.returncode == 1 and f"lacks: {field}" in r.stderr
        assert "Traceback" not in r.stderr, r.stderr
    bad = {**BUDGET, "load_threshold": "eight"}
    r = run(tmp_path, "--jobs", "4", "--wall", "1", budget=bad)
    assert r.returncode == 1 and "load_threshold" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr


def test_committed_budget_file_is_readable_and_is_measured_plus_25_percent():
    b = json.loads((HERE / "time-budget.json").read_text())
    assert abs(b["budget_seconds"] - b["measured_seconds"] * 1.25) < 0.1
    r = subprocess.run(
        [
            sys.executable,
            str(CHECK),
            "--jobs",
            str(b["tests_jobs"]),
            "--wall",
            "1",
            *QUIET,
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
