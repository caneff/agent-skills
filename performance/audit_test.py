"""Tests for performance's mechanical pass over the fixture repo and its answer key.

No test here times anything: durations come from the recorded file in
`fixtures/`, the clock is a stub, and the load is a stub."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from perf_base import DurationsFailed, LoadTooHigh
from perf_cost import cost_rows, parse_junit, run_audit
from perf_patterns import pattern_rows
from performance_audit_test_support import FIX, NOW, recorded_durations


def _key():
    with (FIX / "answer-key.json").open(encoding="utf-8") as f:
        return json.load(f)


def _run(repo, durations=None, now=NOW, load=2.5, **kw):
    return run_audit(
        repo,
        recorded_durations() if durations is None else durations,
        now=now,
        load=load,
        **kw,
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


def _is_pattern(row):
    return row["extra"].get("basis") == "read, not timed"


def _expected_patterns():
    return sorted(tuple(x) for x in _key()["patterns"])


def test_patterns_match_the_answer_key_and_say_read_not_timed(repo):
    rows = [r for r in pattern_rows(repo) if _is_pattern(r)]
    assert (
        sorted((r["file"], r["line"], r["category"]) for r in rows)
        == _expected_patterns()
    )


def test_run_audit_returns_test_cost_rows_only(repo):
    assert {r["category"] for r in _run(repo)} == {"slow-test", "slow-suite"}


@pytest.mark.parametrize(
    "source",
    [
        ["--durations", str(FIX / "durations.json")],
        ["--no-recording", "no JUnit reporter"],
        ["--recording", "{out}"],
    ],
)
def test_run_appends_the_pattern_rows_once_after_the_test_cost_rows(
    repo, tmp_path, monkeypatch, capsys, source
):
    import audit

    out = tmp_path / "rec"
    out.mkdir()
    (out / "run.json").write_text(
        json.dumps({"sweep": None, "exit_code": 0, "why": "no JUnit reporter"})
    )
    monkeypatch.setattr(audit.time, "time", lambda: NOW)
    monkeypatch.setattr(audit.os, "getloadavg", lambda: (2.5, 2.0, 1.0))
    audit.main(["audit.py", "--run", repo, *(a.format(out=out) for a in source)])
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    patterns = [r for r in rows if _is_pattern(r)]
    assert (
        sorted((r["file"], r["line"], r["category"]) for r in patterns)
        == _expected_patterns()
    )
    assert rows[-len(patterns) :] == patterns and len(rows) > len(patterns)


def test_a_test_with_no_measurement_emits_no_finding(repo):
    tests = {r["extra"].get("test") for r in _run(repo)}
    assert "tests/test_app.py::test_unmeasured" not in tests
    assert "tests/test_app.py::test_crawl_all" in tests


def test_a_recording_with_no_measured_test_fails_the_audit():
    d = recorded_durations()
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
    d = recorded_durations()
    d["load_1min"] = 30.0
    with pytest.raises(LoadTooHigh):
        _run(repo, d, load=1.0)


def test_a_recording_with_no_load_refuses(repo):
    d = recorded_durations()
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

from perf_timing import (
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
