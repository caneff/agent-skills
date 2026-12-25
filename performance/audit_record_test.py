"""Tests for performance's recording directory, per-test coverage contexts and the
CLI's `NODE_OPTIONS` check.

Tests that call `record()` stub the clock and the load; the `--record` CLI tests
read the real ones."""

import json
import os
import shutil
import subprocess
import sys

import pytest
from perf_base import DurationsFailed
from perf_cost import context_sole_covers
from perf_cost import parse_junit as _parse_junit
from perf_record import await_stamp, read_recording, record, sweep_id
from performance_audit_test_support import FIX, HERE, NOW, recorded_durations

# --- the recording directory: `--record` stamps it, `--recording` reads it ---

CTX = FIX / "contexts"
SWEEP = "/runs/run-1"
JUNIT_XML = (
    '<testsuites><testsuite><testcase classname="tests.test_app" name="test_crawl_all" '
    'time="42.0"/><testcase classname="tests.test_app" name="test_fast" time="0.02"/>'
    "</testsuite></testsuites>"
)


def _clock(*ticks):
    it = iter(ticks)
    return lambda: next(it)


def _record(
    out, sweep=SWEEP, junit=JUNIT_XML, code=0, loads=(2.0, 3.0), contexts=None, env=None
):
    def run(command):
        if junit is not None:
            (out / "junit.xml").write_text(junit)
        return code

    load = iter(loads)
    return record(
        str(out),
        ["suite"],
        sweep,
        contexts,
        clock=_clock(0.0, NOW),
        loadavg=lambda: (next(load), 0, 0),
        run=run,
        env={} if env is None else env,
    )


def _never_sleep(seconds):
    raise AssertionError(f"slept {seconds} s with the stamp already there")


def test_a_recorded_run_is_read_with_the_larger_load_and_its_sweep(repo, tmp_path):
    out = tmp_path / "rec"
    assert _record(out) == 0
    stamp = json.loads((out / "run.json").read_text())
    assert (stamp["sweep"], stamp["load_1min"], stamp["exit_code"]) == (SWEEP, 3.0, 0)
    rows = read_recording(
        str(out), repo, SWEEP, 0, NOW + 99999, 1.0, sleep=_never_sleep
    )
    slow = [r for r in rows if r["category"] == "slow-test"]
    assert [(r["extra"]["test"], r["extra"]["load_1min"]) for r in slow] == [
        ("tests/test_app.py::test_crawl_all", 3.0)
    ]
    assert (
        "not determined (the suite run recorded no per-test coverage)"
        in slow[0]["summary"]
    )


HOOK_ENV = {
    "NODE_OPTIONS": "--require /home/u/.agents/skills/crap-audit/node-coverage-hook.cjs"
}


def _not_run_why(rows):
    """The test-cost lens's lens-not-run reason in `rows`, or None."""
    for r in rows:
        if r["category"] == "lens-not-run" and r["extra"]["lens"] == "test cost":
            return r["extra"]["why"]
    return None


def test_a_suite_run_under_crap_audits_node_hook_is_not_a_timing(repo, tmp_path):
    # crap-audit instruments sudokupad-sync.user.js (3.7k lines) as Node loads
    # it: every duration of that run is inflated, so the lens must not rank it,
    # and says why in its one lens-not-run row.
    out = tmp_path / "rec"
    _record(out, env=HOOK_ENV)
    assert json.loads((out / "run.json").read_text())["instrumented"] is True
    rows = read_recording(
        str(out), repo, SWEEP, 0, NOW + 99999, 1.0, sleep=_never_sleep
    )
    assert [r["category"] for r in rows] == ["lens-not-run"], rows
    assert "ran instrumented" in str(_not_run_why(rows))


def test_the_hook_named_in_the_command_is_instrumented_too(tmp_path):
    out = tmp_path / "rec"
    record(
        str(out),
        ["node", "--require", "/x/crap-audit/node-coverage-hook.cjs", "t.js"],
        SWEEP,
        clock=_clock(0.0, NOW),
        loadavg=lambda: (1.0, 0, 0),
        run=lambda command: 0,
        env={},
    )
    assert json.loads((out / "run.json").read_text())["instrumented"] is True


def test_a_suite_run_without_the_hook_is_read_as_a_timing(repo, tmp_path):
    out = tmp_path / "rec"
    _record(out, env={"NODE_OPTIONS": "--max-old-space-size=4096"})
    assert json.loads((out / "run.json").read_text())["instrumented"] is False
    rows = read_recording(
        str(out), repo, SWEEP, 0, NOW + 99999, 1.0, sleep=_never_sleep
    )
    assert any(r["category"] == "slow-test" for r in rows)


def test_a_recording_from_another_sweep_is_never_read(tmp_path, repo):
    out = tmp_path / "rec"
    _record(out, sweep="/runs/run-0")
    ticks = iter([0, 0, 5, 10, 10])
    slept = []
    rows = read_recording(
        str(out),
        repo,
        SWEEP,
        10,
        NOW,
        1.0,
        clock=lambda: next(ticks),
        sleep=slept.append,
    )
    assert slept == [10, 5][: len(slept)] and slept
    assert [r["category"] for r in rows if r["extra"].get("lens") == "test cost"] == [
        "lens-not-run"
    ]
    assert "no recording of this sweep" in rows[0]["summary"]
    assert not any(r["category"] == "slow-test" for r in rows)


def test_await_stamp_returns_this_sweeps_stamp_when_it_lands(tmp_path):
    out = tmp_path / "rec"
    out.mkdir()

    def sleep(seconds):
        (out / "run.json").write_text(json.dumps({"sweep": SWEEP}))

    assert await_stamp(str(out), SWEEP, 60, _clock(0, 0), sleep) == {"sweep": SWEEP}


def test_outside_a_sweep_a_missing_stamp_fails_the_audit(tmp_path, repo):
    (tmp_path / "rec").mkdir()
    with pytest.raises(DurationsFailed, match=r"no run\.json"):
        read_recording(str(tmp_path / "rec"), repo, None, 0, NOW, 1.0)


def test_outside_a_sweep_an_old_recording_is_refused(tmp_path, repo):
    _record(tmp_path / "rec", sweep=None)
    with pytest.raises(DurationsFailed, match="not from this run"):
        read_recording(str(tmp_path / "rec"), repo, None, 0, NOW + 7200, 1.0)


def test_a_recording_with_no_load_is_refused_never_filled_in(tmp_path, repo):
    out = tmp_path / "rec"
    _record(out)
    stamp = json.loads((out / "run.json").read_text())
    stamp["load_1min"] = None
    (out / "run.json").write_text(json.dumps(stamp))
    with pytest.raises(DurationsFailed, match="never filled"):
        read_recording(str(out), repo, SWEEP, 0, NOW, 1.0)


def test_a_failed_suite_run_is_not_a_timing(tmp_path, repo):
    assert _record(tmp_path / "rec", code=1) == 1
    with pytest.raises(DurationsFailed, match="exited 1"):
        read_recording(str(tmp_path / "rec"), repo, SWEEP, 0, NOW, 1.0)


def test_a_junit_older_than_its_stamp_is_refused(tmp_path, repo):
    out = tmp_path / "rec"
    _record(out)
    os.utime(out / "junit.xml", (0, 0))
    stamp = json.loads((out / "run.json").read_text())
    stamp["started_at"] = 100.0
    (out / "run.json").write_text(json.dumps(stamp))
    with pytest.raises(DurationsFailed, match="predates"):
        read_recording(str(out), repo, SWEEP, 0, NOW, 1.0)


def test_a_run_that_wrote_no_junit_says_why_and_the_lens_does_not_run(tmp_path, repo):
    out = tmp_path / "rec"
    _record(out, junit=None)
    rows = read_recording(str(out), repo, SWEEP, 0, NOW, 1.0)
    assert rows[0]["category"] == "lens-not-run" and "wrote no" in rows[0]["summary"]


def test_a_stamp_with_only_a_reason_is_read_as_that_reason(tmp_path, repo):
    import audit

    out = tmp_path / "rec"
    manifest = "/runs/run-1/manifests/crap-audit/manifest.json"
    with pytest.raises(SystemExit) as exc:
        audit.main(
            [
                "audit.py",
                "--record",
                str(out),
                "--sweep",
                manifest,
                "--why",
                "TypeScript",
            ]
        )
    assert exc.value.code == 0
    rows = read_recording(str(out), repo, sweep_id(manifest), 0, NOW, 1.0)
    assert rows[0]["extra"] == {"lens": "test cost", "why": "TypeScript"}


def test_two_audits_manifests_name_one_sweep():
    assert sweep_id("/r/run-1/manifests/crap-audit/manifest.json") == sweep_id(
        "/r/run-1/manifests/performance/manifest.json"
    )


def test_the_record_cli_runs_the_suite_after_the_double_dash(tmp_path):
    import audit

    out = tmp_path / "rec"
    with pytest.raises(SystemExit) as exc:
        audit.main(["audit.py", "--record", str(out), "--", "sh", "-c", "exit 4"])
    assert exc.value.code == 4
    assert json.loads((out / "run.json").read_text())["exit_code"] == 4


def test_no_recording_says_why_in_one_row(repo, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 0.0, 0.0))
    audit.main(["audit.py", "--run", repo, "--no-recording", "no JUnit reporter"])
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [r["summary"] for r in rows if r["category"] == "lens-not-run"] == [
        "test cost: not run: no JUnit reporter"
    ]
    assert any(r["category"] == "spawn-in-loop" for r in rows)


def test_nothing_measured_fails_where_a_fast_suite_passes(
    repo, tmp_path, monkeypatch, capsys
):
    import audit

    monkeypatch.setattr(audit.time, "time", lambda: NOW)
    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 0.0, 0.0))
    d = recorded_durations()
    d["tests"] = [dict(t, seconds=0.1) for t in d["tests"]]
    fast = tmp_path / "fast.json"
    fast.write_text(json.dumps(d))
    audit.main(["audit.py", "--run", repo, "--durations", str(fast)])
    assert "measured, none over the floor" in capsys.readouterr().err
    d["tests"] = [dict(t, seconds=None) for t in d["tests"]]
    fast.write_text(json.dumps(d))
    with pytest.raises(SystemExit) as exc:
        audit.main(["audit.py", "--run", repo, "--durations", str(fast)])
    out = capsys.readouterr()
    assert exc.value.code == 2 and "no test" in out.err and out.out == ""


# --- per-test coverage contexts (#2012 P2/C6), over a captured coverage.py run ---


def test_coverage_contexts_name_what_each_test_alone_ran():
    tests = _parse_junit(CTX / "junit.xml", {"check_calc.py"})
    sole, why = context_sole_covers(str(CTX / "coverage.sqlite"), str(CTX), tests)
    assert sole == {
        "check_calc.py::test_add": [],
        "check_calc.py::test_scale": ["calc.py:6-9"],
        "check_calc.py::test_describe_negative[-1]": ["calc.py:14"],
        "check_calc.py::test_describe_negative[-2]": ["calc.py:14"],
        "check_calc.py::test_positive": ["calc.py:15"],
        "check_calc.py::test_nothing_measured": None,
    }
    assert (
        why
        == {
            "check_calc.py::test_nothing_measured": why[
                "check_calc.py::test_nothing_measured"
            ]
        }
        and "no coverage context matches" in why["check_calc.py::test_nothing_measured"]
    )


def test_coverage_data_with_no_test_context_leaves_sole_cover_not_determined(tmp_path):
    import sqlite3

    db = tmp_path / "cov.sqlite"
    shutil.copy(CTX / "coverage.sqlite", db)
    con = sqlite3.connect(db)
    con.execute("delete from context where context != ''")
    con.commit()
    con.close()
    tests = _parse_junit(CTX / "junit.xml", {"check_calc.py"})
    sole, why = context_sole_covers(str(db), str(CTX), tests)
    assert set(sole.values()) == {None}
    assert all("dynamic_context = test_function" in w for w in why.values())


def test_coverage_data_without_branch_arcs_leaves_sole_cover_not_determined(tmp_path):
    import sqlite3

    db = tmp_path / "cov.sqlite"
    shutil.copy(CTX / "coverage.sqlite", db)
    con = sqlite3.connect(db)
    con.execute("delete from arc")
    con.commit()
    con.close()
    tests = _parse_junit(CTX / "junit.xml", {"check_calc.py"})
    sole, why = context_sole_covers(str(db), str(CTX), tests)
    assert set(sole.values()) == {None}
    assert all("`branch = True`" in w for w in why.values())


def test_a_recording_naming_coverage_contexts_puts_them_on_the_rows(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(CTX, root)
    out = tmp_path / "rec"
    slow = (
        (root / "junit.xml")
        .read_text()
        .replace('name="test_scale" time="0.001"', 'name="test_scale" time="7.5"')
    )
    _record(out, junit=slow, contexts=str(root / "coverage.sqlite"))
    rows = read_recording(str(out), str(root), SWEEP, 0, NOW, 1.0)
    assert [
        (r["extra"]["test"], r["extra"]["sole_covers"])
        for r in rows
        if r["category"] == "slow-test"
    ] == [("check_calc.py::test_scale", ["calc.py:6-9"])]


def test_a_sweep_whose_plan_leaves_out_crap_audit_waits_for_nothing(tmp_path, repo):
    sweep = tmp_path / "run-2"
    sweep.mkdir()
    (sweep / "plan.json").write_text(json.dumps({"spawned": ["performance"]}))
    rows = read_recording(
        str(tmp_path / "rec"), repo, str(sweep), 540, NOW, 1.0, sleep=_never_sleep
    )
    assert [r["category"] for r in rows] == ["lens-not-run"], rows
    assert "crap-audit is not in this sweep" in rows[0]["summary"]


def test_a_sweep_with_no_recording_says_only_that_no_recording_appeared(tmp_path, repo):
    ticks = iter([0, 0, 10, 10])
    rows = read_recording(
        str(tmp_path / "rec"),
        repo,
        SWEEP,
        10,
        NOW,
        1.0,
        clock=lambda: next(ticks),
        sleep=lambda s: None,
    )
    assert "no recording of this sweep" in rows[0]["summary"]
    assert [r["category"] for r in rows] == ["lens-not-run"], rows


# --- the CLI reads NODE_OPTIONS from its own environment (#2297) ---


def _record_and_read_by_cli(tmp_path, node_options):
    out, repo = tmp_path / "rec", tmp_path / "repo"
    repo.mkdir()
    junit = '<testsuite><testcase classname="a" name="t" time="9.0"/></testsuite>'
    env = {**os.environ, "NODE_OPTIONS": node_options}
    perf = str(HERE / "audit.py")
    suite = f"printf '%s' '{junit}' > {out}/junit.xml"
    recorded = subprocess.run(
        [sys.executable, perf, "--record", str(out), "--", "sh", "-c", suite],
        env=env,
        capture_output=True,
        text=True,
    )
    assert recorded.returncode == 0, recorded.stderr
    stamp = json.loads((out / "run.json").read_text())
    read = subprocess.run(
        [
            sys.executable,
            perf,
            "--run",
            str(repo),
            "--repo-name",
            "r",
            "--recording",
            str(out),
        ],
        capture_output=True,
        text=True,
    )
    return stamp, read


def test_the_cli_reports_a_suite_run_under_crap_audits_hook_as_not_a_timing(
    tmp_path,
):
    hook = f"--require {HERE.parent}/crap-audit/node-coverage-hook.cjs"
    stamp, read = _record_and_read_by_cli(tmp_path, hook)
    assert stamp["instrumented"] is True
    assert read.returncode == 0, read.stderr
    rows = [json.loads(line) for line in read.stdout.splitlines()]
    assert "ran instrumented" in str(_not_run_why(rows))
