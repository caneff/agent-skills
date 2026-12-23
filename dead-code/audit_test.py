"""Tests for dead-code's vulture parser."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import scratch_run
from audit import KnipFailed, NoPackageJson, parse_knip, parse_vulture, run_knip

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
JS_FIXTURE = HERE / "fixtures" / "js"

SAMPLE = "\n".join(
    [
        "foo.py:12: unused function 'helper' (60% confidence)",
        "bar.py:3: unused import 'os' (90% confidence)",
    ]
)


def test_parse_vulture_rows():
    rows = parse_vulture(SAMPLE)
    assert [
        (r["file"], r["line"], r["category"], r["extra"]["confidence"]) for r in rows
    ] == [
        ("foo.py", 12, "unused-function", 60),
        ("bar.py", 3, "unused-import", 90),
    ]
    assert all(r["bucket"] == "unsure" and r["failure"] == "" for r in rows)
    assert "helper" in rows[0]["summary"] and "os" in rows[1]["summary"]


@pytest.mark.parametrize(
    ("line", "file", "lineno", "needle"),
    [
        (
            "x.py:3: unreachable code after 'return' (100% confidence)",
            "x.py",
            3,
            "return",
        ),
        (
            "x.py:7: unsatisfiable 'if' condition (100% confidence)",
            "x.py",
            7,
            "unsatisfiable",
        ),
        ("x.py:5: redundant if-condition (100% confidence)", "x.py", 5, "redundant"),
        ("y.py:4: unreachable 'else' block (100% confidence)", "y.py", 4, "else"),
    ],
)
def test_unreachable_code_lines_are_unsure_rows(line, file, lineno, needle):
    rows = parse_vulture(line + "\n")
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["file"], row["line"], row["category"], row["bucket"]) == (
        file,
        lineno,
        "unreachable-code",
        "unsure",
    )
    assert row["extra"]["confidence"] == 100
    assert needle in row["summary"]


def test_a_file_vulture_could_not_read_is_an_unreadable_file_row():
    rows = parse_vulture('z.py:1: invalid syntax at "def g(:"\n')
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["file"], row["line"], row["category"], row["bucket"]) == (
        "z.py",
        1,
        "unreadable-file",
        "unsure",
    )
    assert "not checked" in row["summary"]
    assert "invalid syntax" in row["summary"]


def test_a_source_vulture_cannot_decode_is_an_unreadable_file_row():
    rows = parse_vulture(
        'n.py: invalid source code "source code string cannot contain null bytes"\n'
    )
    assert [(r["file"], r["line"], r["category"]) for r in rows] == [
        ("n.py", 1, "unreadable-file")
    ]


def test_a_broken_file_among_good_ones_does_not_stop_the_rows():
    text = "\n".join(
        [
            'z.py:2: invalid syntax at "def g(:"',
            "x.py:1: unused function 'f' (60% confidence)",
            "x.py:3: unreachable code after 'return' (100% confidence)",
        ]
    )
    assert [r["category"] for r in parse_vulture(text)] == [
        "unreadable-file",
        "unused-function",
        "unreachable-code",
    ]


def test_a_crashed_vulture_is_an_error_not_no_rows():
    with pytest.raises(ValueError, match="vulture crashed"):
        parse_vulture("Traceback (most recent call last):\n  File x\n")


@pytest.mark.parametrize(
    "line",
    [
        "/abs/warn.py:2: SyntaxWarning: invalid escape sequence '\\d'",
        "notes.txt:3: something happened",
        "vulture: a line of log text",
    ],
)
def test_a_line_that_is_not_a_finding_or_a_read_failure_is_skipped(line):
    assert parse_vulture(line + "\n") == []


def _knip_json(**issue):
    base = {
        "file": "a.js",
        "files": [],
        "exports": [],
        "types": [],
        "dependencies": [],
        "unlisted": [],
    }
    return json.dumps({"issues": [{**base, **issue}]})


def test_parse_knip_rows_for_files_exports_and_types():
    text = _knip_json(
        files=[{"name": "a.js"}],
        exports=[{"name": "dead", "line": 5, "col": 1, "pos": 9}],
        types=[{"name": "T", "line": 7, "col": 1, "pos": 3}],
    )
    rows = parse_knip(text)
    assert [(r["file"], r["line"], r["category"]) for r in rows] == [
        ("a.js", 1, "unused-file"),
        ("a.js", 5, "unused-export"),
        ("a.js", 7, "unused-type"),
    ]
    assert all(r["bucket"] == "unsure" and r["failure"] == "" for r in rows)
    assert "dead" in rows[1]["summary"]


def test_parse_knip_leaves_dependency_findings_to_the_dependencies_audit():
    text = _knip_json(dependencies=[{"name": "left-pad"}], unlisted=[{"name": "x"}])
    assert parse_knip(text) == []


@pytest.mark.parametrize(
    "text", ["", "not json", "[]", '{"files": []}', '{"issues": "x"}']
)
def test_parse_knip_refuses_output_that_is_not_the_report(text):
    """An answer that is not knip's report must not read as "no findings"."""
    with pytest.raises(KnipFailed):
        parse_knip(text)


def test_run_knip_with_a_missing_tool_fails_rather_than_returning_no_findings(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    with pytest.raises(KnipFailed, match="could not start"):
        run_knip(str(tmp_path), knip_bin=str(tmp_path / "no-such-knip"))


def test_run_knip_with_a_failing_tool_fails_rather_than_returning_no_findings(tmp_path):
    (tmp_path / "package.json").write_text("{}")
    broken = tmp_path / "knip"
    broken.write_text("#!/bin/sh\necho 'boom' >&2\nexit 2\n")
    broken.chmod(0o755)
    with pytest.raises(KnipFailed, match="boom"):
        run_knip(str(tmp_path), knip_bin=str(broken))


def _knip_cli(scope, report_dir, knip_bin):
    return subprocess.run(
        [
            sys.executable,
            str(HERE / "audit.py"),
            "--knip",
            str(scope),
            "--report-dir",
            str(report_dir),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "KNIP_BIN": str(knip_bin)},
    )


def _scope_and_report(tmp_path, package_json=True):
    scope, report = tmp_path / "scope", tmp_path / "report"
    scope.mkdir()
    report.mkdir()
    subprocess.run(["git", "init", "-q", str(scope)], check=True)
    if package_json:
        (scope / "package.json").write_text("{}")
    return scope, report


def test_cli_with_no_package_json_exits_3_and_records_the_gap(tmp_path):
    scope, report = _scope_and_report(tmp_path, package_json=False)
    r = _knip_cli(scope, report, tmp_path / "never-run")
    assert (r.returncode, r.stdout) == (3, ""), r.stdout + r.stderr
    assert r.stderr == "dead-code: JS pass not run: no package.json\n"
    assert (report / "gap.txt").read_text() == "JS pass not run: no package.json"


def test_cli_with_a_report_folder_that_does_not_exist_fails_saying_so(tmp_path):
    scope, _ = _scope_and_report(tmp_path, package_json=False)
    r = _knip_cli(scope, tmp_path / "no-folder", tmp_path / "never-run")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "no such report folder" in r.stderr, r.stderr


def test_cli_with_a_clean_knip_leaves_no_gap(tmp_path):
    scope, report = _scope_and_report(tmp_path)
    knip = tmp_path / "clean-knip"
    knip.write_text("#!/bin/sh\necho '{\"issues\": []}'\n")
    knip.chmod(0o755)
    r = _knip_cli(scope, report, knip)
    assert (r.returncode, r.stdout) == (0, ""), r.stdout + r.stderr
    assert not (report / "gap.txt").exists()


@pytest.mark.parametrize("script", [None, "#!/bin/sh\nexit 2\n", "#!/bin/sh\nexit 3\n"])
def test_cli_with_a_package_json_and_a_failing_knip_is_still_a_failed_audit(
    tmp_path, script
):
    scope, report = _scope_and_report(tmp_path)
    knip = tmp_path / "knip"
    if script:
        knip.write_text(script)
        knip.chmod(0o755)
    r = _knip_cli(scope, report, knip)
    assert (r.returncode, r.stdout) == (2, ""), r.stdout + r.stderr
    assert r.stderr.startswith("dead-code: "), r.stderr
    assert not (report / "gap.txt").exists()


def test_cli_with_a_scope_that_does_not_exist_fails_rather_than_stating_a_gap(
    tmp_path,
):
    _, report = _scope_and_report(tmp_path, package_json=False)
    r = _knip_cli(tmp_path / "typo", report, tmp_path / "never-run")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "no such scope" in r.stderr
    assert not (report / "gap.txt").exists()


def _installed_knip():
    scratch_run.install_node_deps(REPO, 900)
    return str(REPO / "node_modules" / ".bin" / "knip")


def _fake_knip(tmp_path, report):
    """A knip stand-in that prints `report` as its JSON and exits 1, and
    records the directory it ran in."""
    knip = tmp_path / "fake-knip"
    (tmp_path / "report.json").write_text(json.dumps(report))
    knip.write_text(
        f"#!/bin/sh\npwd > '{tmp_path}/ran-in'\ncat '{tmp_path}/report.json'\nexit 1\n"
    )
    knip.chmod(0o755)
    return str(knip)


def test_a_scope_with_no_package_json_of_its_own_runs_knip_from_the_nearest_and_keeps_only_its_rows(
    tmp_path,
):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "package.json").write_text("{}")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    base = {"files": [], "exports": [], "types": []}
    knip = _fake_knip(
        tmp_path,
        {
            "issues": [
                {**base, "file": "src/a.js", "exports": [{"name": "dead", "line": 3}]},
                {**base, "file": "other/b.js", "files": [{"name": "other/b.js"}]},
            ]
        },
    )
    rows = run_knip(str(repo / "src"), knip_bin=knip)
    assert [(r["file"], r["line"], r["category"]) for r in rows] == [
        ("a.js", 3, "unused-export")
    ]
    assert (tmp_path / "ran-in").read_text().strip() == str(repo.resolve())


def test_a_repo_with_no_package_json_fails_naming_it_rather_than_returning_no_findings(
    tmp_path,
):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.js").write_text("export const a = 1;\n")
    with pytest.raises(NoPackageJson):
        run_knip(str(tmp_path), knip_bin=_fake_knip(tmp_path, {"issues": []}))


def test_the_search_stops_at_the_git_top_level_even_with_a_package_json_above_it(
    tmp_path,
):
    (tmp_path / "package.json").write_text("{}")
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with pytest.raises(NoPackageJson):
        run_knip(str(repo / "src"), knip_bin=_fake_knip(tmp_path, {"issues": []}))


def test_real_knip_on_the_js_fixture_matches_the_answer_key():
    """The answer key's raw block is knip's captured output; the table's
    expected rows are what the mechanical pass must reproduce from the real
    tool, the `<script>`-loaded page.js included (it is the judgment pass's
    to rescue, not this pass's)."""
    rows = run_knip(JS_FIXTURE, knip_bin=_installed_knip())
    got = sorted((r["file"], r["category"], r["summary"].split("'")[1]) for r in rows)
    answer_key = json.loads(
        (JS_FIXTURE / "answer-key.json").read_text(encoding="utf-8")
    )
    want = sorted(tuple(x) for x in answer_key["mechanical"])
    assert got == want
