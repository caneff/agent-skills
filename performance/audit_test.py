"""Tests for performance's mechanical pass over the fixture repo and its answer key.

No test here times anything: durations come from the recorded file in
`fixtures/`, the clock is a stub, and the load is a stub."""

import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from audit import (
    DurationsFailed,
    LoadTooHigh,
    cost_rows,
    parse_junit,
    pattern_rows,
    run_audit,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")
NOW = 1_000_100


def _durations():
    with open(os.path.join(FIX, "durations.json"), encoding="utf-8") as f:
        return json.load(f)


def _key():
    with open(os.path.join(FIX, "answer-key.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def repo(tmp_path):
    dest = tmp_path / "repo"
    shutil.copytree(os.path.join(FIX, "repo"), dest)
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


def test_a_test_with_no_measurement_emits_no_finding():
    d = _durations()
    d["tests"] = [dict(t, seconds=None) for t in d["tests"]]
    assert cost_rows(d["tests"]) == []


def test_a_missing_or_negative_seconds_is_not_a_measurement():
    tests = [
        {"test": "a::x", "file": "a", "seconds": -4},
        {"test": "a::y", "file": "a"},
        {"test": "a::z", "file": "a", "seconds": "9"},
    ]
    assert cost_rows(tests) == []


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


def test_pattern_rows_ignore_tests_and_a_loop_invariant_parse_only(tmp_path):
    root = tmp_path
    (root / "m.py").write_text(
        "import json\ndef f(paths):\n    for p in paths:\n        json.loads(p)\n"
    )
    assert pattern_rows(str(root)) == []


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
                os.path.join(FIX, "durations.json"),
            ]
        )
    out = capsys.readouterr()
    assert exc.value.code == 3 and out.out == "" and "refused" in out.err


def test_cli_prints_the_rows_under_the_limit(repo, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.time, "time", lambda: NOW)
    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 2.0, 1.0))
    audit.main(
        ["audit.py", "--run", repo, "--durations", os.path.join(FIX, "durations.json")]
    )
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
    runtime_rows,
    time_command,
    time_main,
    tool_rows,
)

TOOLS = os.path.join(FIX, "tools.json")


def _tool_spec():
    with open(TOOLS, encoding="utf-8") as f:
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
    with pytest.raises(DurationsFailed, match="exit 2"):
        time_command("x", 3, _stub_clock([1, 1, 1]), lambda cmd: 2)


def test_a_lens_with_no_measurement_emits_no_finding(tmp_path):
    assert tool_rows([], runs=3, clock=_stub_clock([]), run=lambda c: 0, load=1) == []
    assert (
        tool_rows(_tool_spec(), runs=0, clock=_stub_clock([]), run=lambda c: 0, load=1)
        == []
    )
    base = tmp_path / "perf-baseline.json"
    base.write_text(json.dumps({"script": "just time", "metrics": {"a": 1.0}}))
    assert runtime_rows(str(tmp_path), "penpa-edit", lambda argv: {}) == []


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
    shutil.copy(os.path.join(FIX, "baseline", "perf-baseline.json"), tmp_path)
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
        time_main(["audit.py", "--time", str(tmp_path), "--tools", TOOLS])
    out = capsys.readouterr()
    assert exc.value.code == 3 and out.out == "" and "refused" in out.err


def test_time_mode_prints_rows_for_the_runtime_lens(tmp_path, monkeypatch, capsys):
    import audit

    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 0.0, 0.0))
    time_main(["audit.py", "--time", str(tmp_path), "--repo-name", "penpa-edit"])
    rows = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert [r["category"] for r in rows] == ["no-timing-script"]
