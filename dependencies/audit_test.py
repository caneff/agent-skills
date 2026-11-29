"""Tests for dependencies' mechanical pass: recorded tool output in, rows out."""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from audit import (
    ToolFailed,
    parse_deptry,
    parse_knip,
    parse_npm_audit,
    parse_npm_outdated,
    parse_pip_audit,
    parse_pip_outdated,
    run_audit,
    run_tool,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")


def _read(rel):
    with open(os.path.join(FIX, rel), encoding="utf-8") as f:
        return f.read()


def _key(rows):
    return sorted((r["file"], r["category"], r["summary"].split("'")[1]) for r in rows)


def _want(tool):
    with open(os.path.join(FIX, "answer-key.json"), encoding="utf-8") as f:
        return sorted(tuple(x) for x in json.load(f)["mechanical"][tool])


@pytest.mark.parametrize(
    "tool, parse, recorded",
    [
        ("knip", parse_knip, "js/knip-output.json"),
        ("npm-audit", parse_npm_audit, "js/npm-audit.json"),
        ("deptry", parse_deptry, "py/deptry-output.json"),
        ("pip-audit", parse_pip_audit, "py/pip-audit-output.json"),
    ],
)
def test_recorded_output_matches_the_answer_key(tool, parse, recorded):
    rows = parse(_read(recorded))
    assert _key(rows) == _want(tool)
    assert all(r["bucket"] == "unsure" and r["failure"] == "" for r in rows)


def test_an_advisory_row_says_reachability_is_not_determined():
    for rows in (
        parse_npm_audit(_read("js/npm-audit.json")),
        parse_pip_audit(_read("py/pip-audit-output.json")),
    ):
        assert rows[0]["extra"]["reachability"] == "not determined"


def test_npm_audit_row_names_severity_and_fix():
    (row,) = parse_npm_audit(_read("js/npm-audit.json"))
    assert row["extra"]["severity"] == "high"
    assert row["extra"]["fix"] == "4.18.1"
    assert row["extra"]["advisories"] == 5


def test_knip_leaves_code_findings_to_dead_code():
    text = json.dumps(
        {
            "issues": [
                {"file": "a.js", "exports": [{"name": "x", "line": 1}], "files": []}
            ]
        }
    )
    assert parse_knip(text) == []


def test_outdated_flags_only_more_than_one_major_behind():
    npm = json.dumps(
        {
            "a": {"current": "1.0.0", "latest": "3.0.0"},
            "b": {"current": "1.0.0", "latest": "2.9.0"},
            "c": {"wanted": "4.17.15", "latest": "4.18.1"},
        }
    )
    assert [r["summary"].split("'")[1] for r in parse_npm_outdated(npm)] == ["a"]
    pip = json.dumps(
        [
            {"name": "x", "version": "1.2", "latest_version": "4.0"},
            {"name": "y", "version": "1.2", "latest_version": "2.0"},
        ]
    )
    assert [r["summary"].split("'")[1] for r in parse_pip_outdated(pip)] == ["x"]


@pytest.mark.parametrize(
    "parse",
    [
        parse_knip,
        parse_npm_audit,
        parse_deptry,
        parse_pip_audit,
        parse_npm_outdated,
        parse_pip_outdated,
    ],
)
@pytest.mark.parametrize(
    "text", ["", "not json", "null", '{"error": {"code": "ENOAUDIT"}}']
)
def test_output_that_is_not_the_report_is_a_failure_not_no_findings(parse, text):
    with pytest.raises(ToolFailed):
        parse(text)


def test_a_missing_tool_fails_naming_it(tmp_path):
    with pytest.raises(ToolFailed, match="deptry is not on PATH"):
        run_tool(
            "deptry", ["."], str(tmp_path), ok=(0, 1), path=str(tmp_path / "empty")
        )


def test_a_failing_tool_fails_naming_it_and_its_stderr(tmp_path):
    tool = tmp_path / "pip-audit"
    tool.write_text("#!/bin/sh\necho boom >&2\nexit 3\n")
    tool.chmod(0o755)
    with pytest.raises(ToolFailed, match="pip-audit exited 3: boom"):
        run_tool("pip-audit", [], str(tmp_path), ok=(0, 1), path=str(tmp_path))


def test_a_repo_with_python_deps_and_no_tools_fails_the_audit_with_no_rows(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    with pytest.raises(ToolFailed, match="deptry is not on PATH"):
        run_audit(str(tmp_path), path=str(tmp_path / "empty"))


def test_a_repo_with_no_manifest_fails_rather_than_returning_no_findings(tmp_path):
    with pytest.raises(
        ToolFailed, match=r"no pyproject\.toml, requirements\.txt or package\.json"
    ):
        run_audit(str(tmp_path), path=os.environ["PATH"])


def test_cli_exits_non_zero_with_no_stdout_when_a_tool_is_missing(tmp_path):
    import subprocess

    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "audit.py"), "--run", str(tmp_path)],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": str(tmp_path / "empty")},
    )
    assert r.returncode == 2 and r.stdout == "", r.stdout + r.stderr
    assert "deptry" in r.stderr


@pytest.mark.parametrize(
    "parse, wrong_container",
    [
        (parse_deptry, "{}"),
        (parse_pip_outdated, "{}"),
        (parse_knip, "[]"),
        (parse_npm_audit, "[]"),
        (parse_pip_audit, "[]"),
        (parse_npm_outdated, "[]"),
    ],
)
def test_an_empty_container_of_the_wrong_kind_is_not_an_empty_report(
    parse, wrong_container
):
    with pytest.raises(ToolFailed):
        parse(wrong_container)


@pytest.mark.parametrize(
    "parse, text",
    [(parse_deptry, "[]"), (parse_pip_outdated, "[]"), (parse_npm_outdated, "{}")],
)
def test_a_report_with_nothing_in_it_is_an_empty_list(parse, text):
    assert parse(text) == []
