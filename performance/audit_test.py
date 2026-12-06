"""Tests for performance's mechanical pass over the fixture repo and its answer key.

No test here times anything: durations come from the recorded file in
`fixtures/`, the clock is a stub, and the load is a stub."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from audit import (
    DurationsFailed,
    LoadTooHigh,
    cost_rows,
    parse_junit,
    pattern_rows,
    run_audit,
)

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
NOW = 1_000_100


def _durations():
    with (FIX / "durations.json").open(encoding="utf-8") as f:
        return json.load(f)


def _key():
    with (FIX / "answer-key.json").open(encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def repo(tmp_path):
    dest = tmp_path / "repo"
    shutil.copytree(FIX / "repo", dest)
    return str(dest)


def _run(repo, durations=None, now=NOW, load=2.5, **kw):
    return run_audit(
        repo, _durations() if durations is None else durations, now=now, load=load, **kw
    )


def test_recorded_durations_rank_slowest_first_and_name_what_each_alone_covers(repo):
    rows = [r for r in _run(repo) if r["category"] == "slow-test"]
    got = [
        (r["extra"]["test"], r["extra"]["seconds"], r["extra"]["sole_covers"])
        for r in rows
    ]
    assert got == [tuple(x) for x in _key()["slow_tests"]]
    assert [r["extra"]["rank"] for r in rows] == [1, 2, 3]
    assert all(r["bucket"] == "unsure" and r["failure"] == "" for r in rows)


def test_suites_are_summed_per_file(repo):
    rows = [r for r in _run(repo) if r["category"] == "slow-suite"]
    assert [(r["file"], r["extra"]["seconds"]) for r in rows] == [
        tuple(x) for x in _key()["slow_suites"]
    ]


def test_patterns_match_the_answer_key_and_say_read_not_timed(repo):
    rows = [r for r in _run(repo) if r["extra"].get("basis") == "read, not timed"]
    assert sorted((r["file"], r["line"], r["category"]) for r in rows) == sorted(
        tuple(x) for x in _key()["patterns"]
    )
    assert not any(r["file"] == "app/fine.py" for r in rows)


def test_a_test_with_no_measurement_emits_no_finding(repo):
    tests = {r["extra"].get("test") for r in _run(repo)}
    assert "tests/test_app.py::test_unmeasured" not in tests
    assert "tests/test_app.py::test_crawl_all" in tests


def test_a_recording_with_no_measured_test_fails_the_audit():
    d = _durations()
    d["tests"] = [dict(t, seconds=None) for t in d["tests"]]
    with pytest.raises(DurationsFailed, match=r"no test .* measured time"):
        cost_rows(d["tests"])


def test_a_missing_or_negative_seconds_is_not_a_measurement():
    tests = [
        {"test": "a::x", "file": "a", "seconds": -4},
        {"test": "a::y", "file": "a"},
        {"test": "a::z", "file": "a", "seconds": "9"},
        {"test": "a::w", "file": "a", "seconds": 6.0},
    ]
    rows = cost_rows(tests)
    assert [r["summary"] for r in rows if r["category"] == "slow-test"] == [
        "a::w took 6 s (rank 1 of 1); sole coverage: not determined "
        "(the recording carries no per-test coverage map)"
    ]
    assert [r["extra"]["seconds"] for r in rows if r["category"] == "slow-suite"] == [
        6.0
    ]


def test_a_load_above_the_limit_refuses(repo):
    with pytest.raises(LoadTooHigh, match=r"26\.0.*24"):
        _run(repo, load=26.0)


def test_the_recorded_load_above_the_limit_refuses_even_when_now_is_calm(repo):
    d = _durations()
    d["load_1min"] = 30.0
    with pytest.raises(LoadTooHigh):
        _run(repo, d, load=1.0)


def test_a_recording_with_no_load_refuses(repo):
    d = _durations()
    del d["load_1min"]
    with pytest.raises(DurationsFailed, match="load_1min"):
        _run(repo, d)


def test_a_stale_recording_refuses(repo):
    with pytest.raises(DurationsFailed, match="not from this run"):
        _run(repo, now=NOW + 7200)


def test_rows_record_the_load_they_ran_under(repo):
    rows = [r for r in _run(repo) if r["category"] == "slow-test"]
    assert {r["extra"]["load_1min"] for r in rows} == {2.5}
    assert {r["extra"]["max_load"] for r in rows} == {24.0}


def test_an_unreadable_durations_shape_fails_never_reads_as_empty(repo):
    with pytest.raises(DurationsFailed):
        _run(repo, {"measured_at": 1, "load_1min": 1})


def test_a_test_with_no_coverage_map_says_so():
    rows = cost_rows([{"test": "a::x", "file": "a.py", "seconds": 5.0}])
    assert rows[0]["extra"]["sole_covers"] is None
    assert (
        "sole coverage: not determined (the recording carries no per-test"
        in (rows[0]["summary"])
    )


def test_parse_junit_reads_per_test_seconds_and_a_failing_run_is_refused(tmp_path):
    xml = tmp_path / "junit.xml"
    xml.write_text(
        '<testsuites><testsuite><testcase classname="tests.test_app" name="test_a" time="1.5"/>'
        '<testcase classname="tests.test_app" name="test_b" time="0.25"/></testsuite></testsuites>'
    )
    got = parse_junit(str(xml), {"tests/test_app.py"})
    assert [(t["test"], t["file"], t["seconds"]) for t in got] == [
        ("tests/test_app.py::test_a", "tests/test_app.py", 1.5),
        ("tests/test_app.py::test_b", "tests/test_app.py", 0.25),
    ]
    xml.write_text("<testsuites>")
    with pytest.raises(DurationsFailed):
        parse_junit(str(xml), set())


SPAWN_IN_LOOP = (
    "import subprocess\ndef f(xs):\n    for x in xs:\n        subprocess.run(x)\n"
)


def test_pattern_rows_ignore_test_files(tmp_path):
    (tmp_path / "m.py").write_text(SPAWN_IN_LOOP)
    (tmp_path / "test_m.py").write_text(SPAWN_IN_LOOP)
    (tmp_path / "m_test.py").write_text(SPAWN_IN_LOOP)
    assert [r["file"] for r in pattern_rows(str(tmp_path))] == ["m.py"]


def test_a_parse_of_the_loop_variable_is_not_a_repeated_parse(tmp_path):
    (tmp_path / "m.py").write_text(
        "import json\ndef f(paths):\n    for p in paths:\n        json.loads(p)\n"
    )
    assert pattern_rows(str(tmp_path)) == []


def test_a_repo_with_no_python_says_the_pattern_lens_did_not_run(tmp_path):
    (tmp_path / "page.js").write_text("for (const x of xs) fetch(x);\n")
    rows = pattern_rows(str(tmp_path))
    assert [(r["category"], r["extra"]["lens"]) for r in rows] == [
        ("lens-not-run", "code patterns")
    ]


def test_cli_refuses_above_the_limit_with_exit_3_and_no_rows(repo, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.time, "time", lambda: NOW)
    monkeypatch.setattr(audit.os, "getloadavg", lambda: (30.0, 20.0, 10.0))
    with pytest.raises(SystemExit) as exc:
        audit.main(
            [
                "audit.py",
                "--run",
                repo,
                "--durations",
                str(FIX / "durations.json"),
            ]
        )
    out = capsys.readouterr()
    assert exc.value.code == 3 and out.out == "" and "refused" in out.err


def test_cli_prints_the_rows_under_the_limit(repo, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.time, "time", lambda: NOW)
    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 2.0, 1.0))
    audit.main(["audit.py", "--run", repo, "--durations", str(FIX / "durations.json")])
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert {r["category"] for r in rows} >= {"slow-test", "slow-suite", "spawn-in-loop"}


def test_check_load_exits_3_above_the_limit(monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.os, "getloadavg", lambda: (25.0, 0.0, 0.0))
    with pytest.raises(SystemExit) as exc:
        audit.main(["audit.py", "--check-load"])
    assert exc.value.code == 3


def test_a_while_loop_that_rebinds_the_parsed_name_is_not_a_repeated_parse(tmp_path):
    (tmp_path / "m.py").write_text(
        "import json\n"
        "def f(buf):\n"
        "    while b'\\n' in buf:\n"
        "        line, buf = buf.split(b'\\n', 1)\n"
        "        json.loads(line)\n"
    )
    assert pattern_rows(str(tmp_path)) == []


# --- tool latency and shipped runtime (#2080): stubbed clock and runner ---

from audit import (
    repo_name,
    runtime_rows,
    time_command,
    tool_rows,
)

TOOLS = FIX / "tools.json"


def _tool_spec():
    with TOOLS.open(encoding="utf-8") as f:
        return json.load(f)


def _stub_clock(durations):
    """A clock whose k-th (start, end) pair is `durations[k]` apart."""
    ticks = []
    for d in durations:
        ticks += [0.0, d]
    it = iter(ticks)
    return lambda: next(it)


def test_repeated_stubbed_timings_report_median_and_worst():
    secs = _key()["tool_latency"]["stub_seconds"]
    spec = _tool_spec()
    calls = iter([d for t in spec for d in secs[t["tool"]]])
    clock = _stub_clock([next(calls) for _ in range(6)])
    rows = tool_rows(spec, runs=3, clock=clock, run=lambda cmd: 0, load=2.5)
    assert [
        (r["extra"]["tool"], r["extra"]["median"], r["extra"]["worst"]) for r in rows
    ] == [tuple(x) for x in _key()["tool_latency"]["rows"]]
    assert {r["category"] for r in rows} == {"tool-latency"}
    assert all(r["extra"]["runs"] == 3 and r["extra"]["load_1min"] == 2.5 for r in rows)


def test_a_tool_that_exits_non_zero_fails_the_audit_never_a_timing():
    with pytest.raises(DurationsFailed, match=r"^`x` exited 2, not timed$"):
        time_command("x", 3, _stub_clock([1, 1, 1]), lambda cmd: 2)


def test_a_tool_lens_with_no_tool_or_no_run_fails_never_reads_as_empty():
    with pytest.raises(DurationsFailed, match="lists no tool"):
        tool_rows([], runs=3, clock=_stub_clock([]), run=lambda c: 0, load=1)
    with pytest.raises(DurationsFailed, match="0 runs"):
        tool_rows(_tool_spec(), runs=0, clock=_stub_clock([]), run=lambda c: 0, load=1)


def test_a_timing_script_that_measures_no_baselined_metric_fails(tmp_path):
    base = tmp_path / "perf-baseline.json"
    base.write_text(json.dumps({"script": "just time", "metrics": {"a": 1.0}}))
    with pytest.raises(DurationsFailed, match="measured none"):
        runtime_rows(str(tmp_path), "penpa-edit", lambda argv: {})


def test_time_mode_refuses_zero_runs_with_a_usage_error(tmp_path, capsys):
    import audit

    with pytest.raises(SystemExit) as exc:
        audit.main(
            ["audit.py", "--time", str(tmp_path), "--tools", str(TOOLS), "--runs", "0"]
        )
    assert exc.value.code != 0 and "positive" in capsys.readouterr().err


def test_time_mode_with_nothing_to_time_fails(tmp_path, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 0.0, 0.0))
    with pytest.raises(SystemExit) as exc:
        audit.main(["audit.py", "--time", str(tmp_path), "--repo-name", "agent-skills"])
    out = capsys.readouterr()
    assert exc.value.code == 2 and out.out == "" and "nothing measured" in out.err


def test_a_malformed_tool_spec_fails_never_reads_as_empty():
    with pytest.raises(DurationsFailed):
        tool_rows(
            [{"tool": "x"}], runs=3, clock=_stub_clock([]), run=lambda c: 0, load=1
        )
    with pytest.raises(DurationsFailed):
        tool_rows({"tool": "x"}, runs=3, clock=_stub_clock([]), run=lambda c: 0, load=1)


def test_a_missing_baseline_emits_the_one_no_timing_script_finding(tmp_path):
    rows = runtime_rows(str(tmp_path), "sudokupad-scripts", lambda argv: {"a": 1.0})
    assert [r["category"] for r in rows] == ["no-timing-script"]
    assert rows[0]["bucket"] == "unsure"


def test_a_baseline_naming_no_script_is_the_same_one_finding(tmp_path):
    (tmp_path / "perf-baseline.json").write_text(json.dumps({"metrics": {"a": 1.0}}))
    rows = runtime_rows(str(tmp_path), "penpa-edit", lambda argv: {"a": 1.0})
    assert [r["category"] for r in rows] == ["no-timing-script"]


def test_a_repo_that_ships_nothing_gets_no_runtime_lens(tmp_path):
    assert runtime_rows(str(tmp_path), "agent-skills", lambda argv: {"a": 1.0}) == []


def test_shipped_runtime_findings_are_numbers_against_the_baseline(tmp_path):
    shutil.copy(FIX / "baseline" / "perf-baseline.json", tmp_path)
    seen = []

    def run(argv):
        seen.append(argv)
        return _key()["shipped_runtime"]["stub_measured"]

    rows = runtime_rows(str(tmp_path), "penpa-edit", run, load=2.5)
    assert seen == [["just", "time"]]
    assert [
        (
            r["extra"]["metric"],
            r["extra"]["baseline"],
            r["extra"]["seconds"],
            r["extra"]["ratio"],
        )
        for r in rows
    ] == [tuple(x) for x in _key()["shipped_runtime"]["rows"]]
    assert {r["category"] for r in rows} == {"shipped-runtime"}
    assert not any(r["extra"]["metric"] == "gone" for r in rows)


def test_a_timing_script_that_prints_garbage_fails_the_audit(tmp_path):
    import audit

    (tmp_path / "perf-baseline.json").write_text(
        json.dumps({"script": "true", "metrics": {"a": 1.0}})
    )
    with pytest.raises(DurationsFailed):
        runtime_rows(
            str(tmp_path), "penpa-edit", audit.run_timing_script_in(str(tmp_path))
        )


def test_time_mode_refuses_above_the_limit_before_timing_anything(
    tmp_path, monkeypatch, capsys
):
    import audit

    monkeypatch.setattr(audit.os, "getloadavg", lambda: (30.0, 0.0, 0.0))
    with pytest.raises(SystemExit) as exc:
        audit.main(["audit.py", "--time", str(tmp_path), "--tools", str(TOOLS)])
    out = capsys.readouterr()
    assert exc.value.code == 3 and out.out == "" and "refused" in out.err


def test_time_mode_prints_rows_for_the_runtime_lens(tmp_path, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 0.0, 0.0))
    audit.main(["audit.py", "--time", str(tmp_path), "--repo-name", "penpa-edit"])
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [r["category"] for r in rows] == ["no-timing-script"]


def _git(*args, cwd):
    import subprocess

    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_a_sweep_checkout_is_named_from_its_origin_not_its_directory(tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    _git("init", "-q", cwd=checkout)
    _git(
        "remote",
        "add",
        "origin",
        "https://github.com/someone/penpa-edit.git",
        cwd=checkout,
    )
    assert repo_name(str(checkout)) == "penpa-edit"
    plain = tmp_path / "sudokupad-scripts"
    plain.mkdir()
    assert repo_name(str(plain)) == "sudokupad-scripts"


# --- the CLI's usage (#2012 S4) ---


@pytest.mark.parametrize(
    "argv",
    [
        ["--run", "."],
        [],
        ["--record", "x"],
        ["--run", ".", "--durations", "a", "--recording", "b"],
    ],
)
def test_a_bad_command_line_prints_usage_and_exits_non_zero(argv, capsys):
    import audit

    with pytest.raises(SystemExit) as exc:
        audit.main(["audit.py", *argv])
    assert exc.value.code not in (0, None)
    assert capsys.readouterr().err.startswith("usage: audit.py")


# --- the recording directory: `--record` stamps it, `--recording` reads it ---

from audit import (
    await_stamp,
    context_sole_covers,
    read_recording,
    record,
    sweep_id,
)
from audit import (
    parse_junit as _parse_junit,
)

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
    assert not any(r["category"] == "slow-test" for r in rows)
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
    d = _durations()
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
    cost = [r for r in rows if r["extra"].get("lens") == "test cost"]
    assert [r["category"] for r in cost] == ["lens-not-run"]
    assert "crap-audit is not in this sweep" in cost[0]["summary"]
    assert any(r["extra"].get("basis") == "read, not timed" for r in rows), rows


def test_a_sweep_with_no_recording_still_reports_its_code_patterns(tmp_path, repo):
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
    assert any(r["extra"].get("basis") == "read, not timed" for r in rows), rows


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
