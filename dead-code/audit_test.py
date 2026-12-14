"""Tests for dead-code's vulture parser."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import KnipFailed, parse_knip, parse_vulture, run_knip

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


def test_parse_vulture_skips_lines_outside_the_contract():
    assert (
        parse_vulture("foo.py:1: unreachable code after 'return' (100% confidence)\n")
        == []
    )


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


def test_cli_exits_non_zero_when_the_tool_fails(tmp_path):
    r = subprocess.run(
        [sys.executable, str(HERE / "audit.py"), "--knip", str(tmp_path)],
        capture_output=True,
        text=True,
        env={**os.environ, "KNIP_BIN": str(tmp_path / "missing")},
    )
    assert r.returncode != 0 and r.stdout == "", r.stdout + r.stderr
    assert r.stderr.startswith("dead-code: "), r.stderr


def _installed_knip():
    subprocess.run(
        ["bash", str(REPO / "all-audits" / "harness" / "node-bootstrap.sh")],
        check=True,
    )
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
    with pytest.raises(KnipFailed, match=r"needs a package\.json"):
        run_knip(str(tmp_path), knip_bin=_fake_knip(tmp_path, {"issues": []}))


def test_the_search_stops_at_the_git_top_level_even_with_a_package_json_above_it(
    tmp_path,
):
    (tmp_path / "package.json").write_text("{}")
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    with pytest.raises(KnipFailed, match=r"needs a package\.json"):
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
