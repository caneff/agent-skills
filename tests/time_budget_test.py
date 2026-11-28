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
}


def run(tmp_path, *args, budget=BUDGET):
    f = tmp_path / "b.json"
    if budget is not None:
        f.write_text(budget if isinstance(budget, str) else json.dumps(budget))
    return subprocess.run(
        [sys.executable, str(CHECK), "--budget-file", str(f), *args],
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


def test_other_job_count_is_not_judged_and_says_so(tmp_path):
    r = run(tmp_path, "--jobs", "32", "--wall", "9999")
    assert (
        r.returncode == 0 and "NOT JUDGED" in r.stdout and "TESTS_JOBS=32" in r.stdout
    )


def test_unreadable_timing_fails(tmp_path):
    for wall in ("", "abc", "nan", "-3", "0"):
        r = run(tmp_path, "--jobs", "4", "--wall", wall)
        assert r.returncode == 1 and "UNREADABLE" in r.stderr, wall


def test_unreadable_job_count_fails(tmp_path):
    r = run(tmp_path, "--jobs", "many", "--wall", "10")
    assert r.returncode == 1 and "UNREADABLE" in r.stderr


def test_bad_budget_file_fails(tmp_path):
    for budget in (None, "{not json", "[]", {**BUDGET, "budget_seconds": "x"}):
        r = run(tmp_path, "--jobs", "4", "--wall", "1", budget=budget)
        assert r.returncode == 1 and "UNREADABLE" in r.stderr, budget
    lacking = {k: v for k, v in BUDGET.items() if k != "box"}
    r = run(tmp_path, "--jobs", "4", "--wall", "1", budget=lacking)
    assert r.returncode == 1 and "lacks: box" in r.stderr


def rec(mode, status, wall):
    return json.dumps({"mode": mode, "status": status, "wall_total": wall})


def test_latest_run_reads_newest_full_pass(tmp_path):
    d = tmp_path / "runs"
    d.mkdir()
    (d / "runs.jsonl").write_text(
        "\n".join(
            [
                rec("full", "pass", 10),
                "damaged{",
                rec("full", "pass", 130),
                rec("full", "fail", 10),
                rec("narrowed", "pass", 10),
            ]
        )
    )
    r = run(tmp_path, "--jobs", "4", "--latest-run", str(d))
    assert r.returncode == 1 and "OVER BUDGET: 130.0s" in r.stderr


def test_latest_run_without_full_pass_fails(tmp_path):
    d = tmp_path / "runs"
    d.mkdir()
    (d / "runs.jsonl").write_text(rec("full", "incomplete", 5))
    r = run(tmp_path, "--jobs", "4", "--latest-run", str(d))
    assert r.returncode == 1 and "no full passing run record" in r.stderr
    r = run(tmp_path, "--jobs", "4", "--latest-run", str(tmp_path / "missing"))
    assert r.returncode == 1 and "UNREADABLE" in r.stderr


def test_committed_budget_file_is_readable_and_is_measured_plus_25_percent():
    b = json.loads((HERE / "time-budget.json").read_text())
    assert abs(b["budget_seconds"] - b["measured_seconds"] * 1.25) < 0.1
    r = subprocess.run(
        [sys.executable, str(CHECK), "--jobs", str(b["tests_jobs"]), "--wall", "1"],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
