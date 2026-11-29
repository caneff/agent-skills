"""sweep_numbers.py (#2081): each number from a fixture checkout with a
stubbed clock and load, and a missing source is missing, never 0."""

import json
import os
import subprocess
from pathlib import Path

import pytest
import stored_sweeps
import sweep_numbers as sn

auditlib = sn.auditlib  # on the path sweep_numbers sets


def _checkout(path, files):
    os.makedirs(path, exist_ok=True)
    for name, text in files.items():
        full = os.path.join(path, name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        Path(full).write_text(text)
    subprocess.run(["git", "-C", path, "init", "-q"], check=True)
    subprocess.run(["git", "-C", path, "add", "-A"], check=True)
    return str(path)


def test_lines_by_language_and_test_count(tmp_path):
    repo = _checkout(
        tmp_path / "r",
        {
            "a.py": "x = 1\ny = 2\n",
            "a_test.py": "def test_one():\n    pass\n\ndef test_two():\n    pass\n",
            "b.sh": "echo\n",
            "web.test.js": "it('a', () => {})\ntest('b', () => {})\n",
        },
    )
    tracked = auditlib.tracked_source(repo)
    assert sn.lines_by_language(repo, tracked) == {
        "Python": 7,
        "Shell": 1,
        "JavaScript": 2,
    }
    assert sn.count_tests(repo, tracked) == 4


def test_no_recognised_test_file_is_missing_not_zero(tmp_path):
    repo = _checkout(tmp_path / "r", {"a.py": "x = 1\n"})
    tracked = auditlib.tracked_source(repo)
    assert sn.is_missing(sn.count_tests(repo, tracked))


def test_go_bats_and_rust_tests_are_counted(tmp_path):
    repo = _checkout(
        tmp_path / "r",
        {
            "x_test.go": "func TestA(t *testing.T) {}\nfunc helper() {}\n",
            "t.bats": "@test 'a' {\n}\n@test 'b' {\n}\n",
            "src/lib.rs": "#[test]\nfn a() {}\n#[tokio::test]\nasync fn b() {}\n",
        },
    )
    assert sn.count_tests(repo, auditlib.tracked_source(repo)) == 5


def test_a_test_file_of_a_kind_not_counted_makes_the_count_partial(tmp_path):
    """P8: this repo's `tests/*.test.sh` are suites its runner selects; a
    count that skipped them is never shown as the full count."""
    repo = _checkout(
        tmp_path / "r",
        {
            "a_test.py": "def test_one():\n    pass\n",
            "tests/x.test.sh": "echo ok\n",
            "tests/y.test.sh": "echo ok\n",
            "tests/all.sh": "echo runner\n",
        },
    )
    got = sn.count_tests(repo, auditlib.tracked_source(repo))
    assert got == {"partial": 1, "uncounted": {"*.test.sh": 2}}
    (row,) = [
        v
        for l, v, _ in sn.rows({"numbers": _nums(tests=got), "previous": None})
        if l == "Tests"
    ]
    assert row == "1 (partial; not counted: 2 *.test.sh)"


def test_only_test_files_of_kinds_not_counted_is_missing_naming_them(tmp_path):
    repo = _checkout(tmp_path / "r", {"tests/x.test.sh": "echo\n"})
    got = sn.count_tests(repo, auditlib.tracked_source(repo))
    assert sn.is_missing(got) and "1 *.test.sh" in got["missing"], got


SEAM = "## End-to-end seam\n\n- **Seam**: `bash tests/all.sh`\n"


def test_seam_seconds_comes_from_the_stubbed_clock_and_the_declared_command(tmp_path):
    repo = _checkout(tmp_path / "r", {"AGENTS.md": SEAM})
    ticks, ran = iter([100.0, 142.34]), []
    got = sn.seam_seconds(
        repo,
        run=lambda cmd, cwd, t: ran.append((cmd, cwd)) or 0,
        clock=lambda: next(ticks),
        load=lambda: 3.25,
    )
    assert got == (42.3, 3.25) and ran == [("bash tests/all.sh", repo)]


@pytest.mark.parametrize(
    "agents,want",
    [
        ("## End-to-end seam\n- **Seam:** `make all`\n", "make all"),
        ("## Other\n- **Seam**: `make all`\n", None),
        ("## End-to-end seam\n```\n- **Seam**: `make all`\n```\n", None),
    ],
)
def test_the_seam_is_read_from_its_section_by_the_shared_reader(tmp_path, agents, want):
    repo = _checkout(tmp_path / "r", {"AGENTS.md": agents})
    assert sn.declared_seam(repo) == want


def test_the_seam_is_not_timed_on_an_only_or_short_sweep(tmp_path):
    ran = []
    got, load = sn.seam_seconds(
        _checkout(tmp_path / "r", {"AGENTS.md": SEAM}),
        timed=False,
        run=lambda *a: ran.append(a) or 0,
        load=lambda: 1.0,
    )
    assert ran == [] and load is None and "--only or --short" in got["missing"]


def test_the_seam_is_not_timed_above_performances_load_limit(tmp_path):
    ran = []
    got, load = sn.seam_seconds(
        _checkout(tmp_path / "r", {"AGENTS.md": SEAM}),
        run=lambda *a: ran.append(a) or 0,
        clock=lambda: 0.0,
        load=lambda: sn.performance.MAX_LOAD + 1,
    )
    assert ran == [] and load is None
    assert sn.is_missing(got) and "above the limit" in got["missing"], got


@pytest.mark.parametrize(
    "files,run,why",
    [
        ({"a.py": "x\n"}, lambda *a: 0, "declares no seam"),
        (
            {"AGENTS.md": "## End-to-end seam\n- **Seam**: `make`\n"},
            lambda *a: 2,
            "exited 2",
        ),
        (
            {"AGENTS.md": "## End-to-end seam\n- **Seam**: `make`\n"},
            lambda *a: (_ for _ in ()).throw(subprocess.TimeoutExpired("make", 1)),
            "passed",
        ),
    ],
)
def test_seam_seconds_missing_when_none_declared_red_or_timed_out(
    tmp_path, files, run, why
):
    got, _ = sn.seam_seconds(
        _checkout(tmp_path / "r", files), run=run, clock=lambda: 0.0, load=lambda: 0.0
    )
    assert sn.is_missing(got) and why in got["missing"], got


def test_seam_switched_off_by_the_environment_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv(sn.NO_SEAM_ENV, "1")
    got, _ = sn.seam_seconds(
        _checkout(tmp_path / "r", {"AGENTS.md": SEAM}),
        run=lambda *a: 0,
    )
    assert sn.is_missing(got) and sn.NO_SEAM_ENV in got["missing"]


def _manifest(manifests, body):
    os.makedirs(os.path.join(manifests, "duplication"))
    Path(manifests, "duplication", "manifest.json").write_text(json.dumps(body))


def test_clone_percent_reads_the_manifest_and_a_zero_is_a_zero(tmp_path):
    _manifest(str(tmp_path), {"report_path": "x", "numbers": {"clone_percent": 0}})
    assert sn.clone_percent(str(tmp_path), {"duplication"}) == 0


@pytest.mark.parametrize(
    "body",
    [
        {"report_path": "x"},
        {"report_path": "x", "numbers": {"clone_percent": "3%"}},
        {"report_path": "x", "numbers": {"clone_percent": True}},
    ],
)
def test_clone_percent_missing_without_a_numeric_figure(tmp_path, body):
    _manifest(str(tmp_path), body)
    assert sn.is_missing(sn.clone_percent(str(tmp_path), {"duplication"}))


def test_clone_percent_missing_when_the_audit_did_not_run_even_with_a_manifest_on_disk(
    tmp_path,
):
    _manifest(str(tmp_path), {"report_path": "x", "numbers": {"clone_percent": 5}})
    assert sn.is_missing(sn.clone_percent(str(tmp_path), set()))


def _crap_log(collection, rows):
    os.makedirs(os.path.join(collection, "crap-audit"))
    with open(os.path.join(collection, "crap-audit", "findings.jsonl"), "w") as f:
        for r in rows:
            f.write((r if isinstance(r, str) else json.dumps(r)) + "\n")


def _crap_row(n, crap):
    return {
        "file": f"m{n}.py",
        "line": n,
        "summary": f"fn{n} scores CRAP {crap}",
        "extra": {"crap": crap},
    }


def test_worst_crap_is_the_ten_highest_in_order(tmp_path):
    _crap_log(str(tmp_path), [_crap_row(n, float(n)) for n in range(1, 15)])
    got = sn.worst_crap(str(tmp_path), {"crap-audit"})
    assert [r["crap"] for r in got] == [
        14.0,
        13.0,
        12.0,
        11.0,
        10.0,
        9.0,
        8.0,
        7.0,
        6.0,
        5.0,
    ]
    assert got[0]["name"] == "fn14"


def test_worst_crap_empty_log_is_an_empty_list_but_no_log_or_bad_row_is_missing(
    tmp_path,
):
    a, b, c = (str(tmp_path / n) for n in "abc")
    _crap_log(a, [])
    assert sn.worst_crap(a, {"crap-audit"}) == []
    os.makedirs(b)
    assert sn.is_missing(sn.worst_crap(b, {"crap-audit"}))
    _crap_log(c, [{"file": "x.py", "line": 1, "summary": "no score"}])
    assert sn.is_missing(sn.worst_crap(c, {"crap-audit"}))
    assert sn.is_missing(sn.worst_crap(a, set()))


def _nums(**over):
    base = {
        "lines": {"Python": 10},
        "tests": 3,
        "seam_seconds": 5.0,
        "clone_percent": 2.0,
        "worst_crap": [{"name": "f", "file": "a.py", "line": 1, "crap": 30.0}],
    }
    return {**base, **over}


def test_rows_without_a_previous_sweep_have_no_change(tmp_path):
    out = sn.rows({"numbers": _nums(), "previous": None})
    assert out and all(change is None for _, _, change in out)


def test_rows_show_each_change_against_the_previous_sweep():
    prev = _nums(
        lines={"Python": 4, "Shell": 2},
        tests=1,
        seam_seconds=7.5,
        clone_percent=2.0,
        worst_crap=[{"name": "f", "file": "a.py", "line": 1, "crap": 20.0}],
    )
    got = {
        label: (value, change)
        for label, value, change in sn.rows(
            {"numbers": _nums(), "previous": {"sweep": "s", "numbers": prev}}
        )
    }
    assert got["Tracked lines, total"] == ("10", "+4")
    assert got["Tracked lines, Python"] == ("10", "+6")
    assert got["Tracked lines, Shell"] == ("0", "-2")
    assert got["Tests"] == ("3", "+2")
    assert got["Full-seam seconds"] == ("5 s", "-2.5 s")
    assert got["Clone percentage"] == ("2%", "no change")
    assert got["Ten worst CRAP scores"][1] == "worst score +10"


def test_the_seam_row_shows_the_load_it_ran_under():
    (row,) = [
        v
        for l, v, _ in sn.rows({"numbers": _nums(seam_load=2.5), "previous": None})
        if l == "Full-seam seconds"
    ]
    assert row == "5 s (1-minute load 2.5)"


def test_a_partial_test_count_compares_only_with_a_partial_one():
    part = lambda n: {"partial": n, "uncounted": {"*.test.sh": 3}}

    def change(now, before):
        doc = {
            "numbers": _nums(tests=now),
            "previous": {"sweep": "s", "numbers": _nums(tests=before)},
        }
        return {l: c for l, _, c in sn.rows(doc)}["Tests"]

    assert change(part(5), part(3)) == "+2"
    assert change(part(5), 3) == "not comparable: a partial count now"
    assert change(5, part(3)) == "not comparable: a partial count in the last sweep"


def test_a_missing_side_is_never_a_change():
    prev = _nums(seam_seconds=sn.missing("no seam"))
    got = {
        l: (v, c)
        for l, v, c in sn.rows(
            {
                "numbers": _nums(clone_percent=sn.missing("did not run")),
                "previous": {"sweep": "s", "numbers": prev},
            }
        )
    }
    assert got["Full-seam seconds"][1] == "not comparable: missing in the last sweep"
    assert (
        got["Clone percentage"][0].startswith("missing:")
        and "not comparable" in got["Clone percentage"][1]
    )


def test_a_previous_sweep_with_no_numbers_says_so_in_every_row():
    out = sn.rows(
        {"numbers": _nums(), "previous": {"sweep": "s", "why": "no sweep-numbers.json"}}
    )
    assert all("no sweep-numbers.json" in change for _, _, change in out)


def test_previous_of_reads_the_newest_earlier_stored_sweep_only(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    base = os.path.join(stored_sweeps.stored_sweeps_base(), "alpha")
    for sweep, tests in (
        ("20260101-000000", 1),
        ("20260102-000000", 2),
        ("20260103-000000", 9),
    ):
        os.makedirs(os.path.join(base, sweep, "collection"))
        sn.write(
            os.path.join(base, sweep, "collection"),
            {"numbers": _nums(tests=tests), "previous": None},
        )
    assert sn.previous_of("alpha", "20260102-000000")["numbers"]["tests"] == 1
    assert sn.previous_of("alpha", "20260101-000000") is None
    os.remove(os.path.join(base, "20260103-000000", "collection", sn.FILE))
    assert "why" in sn.previous_of("alpha", "20260104-000000")
