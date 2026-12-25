"""Tests for dependencies' mechanical pass: recorded tool output in, rows out."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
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

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"


def _read(rel):
    return (FIX / rel).read_text(encoding="utf-8")


def _key(rows):
    return sorted((r["file"], r["category"], r["summary"].split("'")[1]) for r in rows)


def _want(tool):
    key = json.loads((FIX / "answer-key.json").read_text(encoding="utf-8"))
    return sorted(tuple(x) for x in key["mechanical"][tool])


@pytest.mark.parametrize(
    "tool, parse, recorded",
    [
        ("knip", parse_knip, "js/knip-output.json"),
        ("npm-audit", parse_npm_audit, "js/npm-audit.json"),
        ("deptry", parse_deptry, "py/deptry-output.json"),
        ("pip-audit", parse_pip_audit, "py/pip-audit-output.json"),
        ("npm-outdated", parse_npm_outdated, "js/npm-outdated.json"),
        ("pip-outdated", parse_pip_outdated, "py/pip-outdated.json"),
    ],
)
def test_recorded_output_matches_the_answer_key(tool, parse, recorded):
    rows = parse(_read(recorded))
    assert _key(rows) == _want(tool)
    assert all(r["bucket"] == "unsure" and r["failure"] == "" for r in rows)


def test_recorded_npm_outdated_entries_are_measured_not_skipped():
    """The key's empty list holds because both recorded gaps are under two
    majors: widen lodash's and the same recording yields its row."""
    report = json.loads(_read("js/npm-outdated.json"))
    report["lodash"]["latest"] = "6.0.0"
    (row,) = parse_npm_outdated(json.dumps(report))
    assert row["summary"] == (
        "dependency 'lodash' is 2 major versions behind: 4.17.15 -> 6.0.0"
    )


def test_a_git_or_unregistered_npm_entry_is_a_row_not_a_failed_audit():
    """npm 6 printed `latest: git` for a git dependency; an unregistered one
    has no `latest`. npm 11.15.0 omits both (tried on 2026-11-29), so these
    entries are npm 6's shape added to the recorded report."""
    report = json.loads(_read("js/npm-outdated.json"))
    report["left-pad"] = {"current": "1.1.0", "wanted": "git", "latest": "git"}
    report["private-pkg"] = {"current": "1.0.0", "wanted": "1.0.0"}
    rows = parse_npm_outdated(json.dumps(report))
    assert sorted(r["summary"] for r in rows) == [
        "dependency 'left-pad' has no registry version to compare "
        "(1.1.0 -> git): its major gap is not checked",
        "dependency 'private-pkg' has no registry version to compare "
        "(1.0.0 -> None): its major gap is not checked",
    ]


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


def _fake(bindir, name, body):
    tool = bindir / name
    tool.write_text("#!/bin/sh\n" + body)
    tool.chmod(0o755)


def _python_repo(tmp_path, *manifests):
    """A repo holding `manifests` and a `.venv`, and a PATH of fake tools that
    print the recorded output and log their arguments to `calls`."""
    repo = tmp_path / "repo"
    (repo / ".venv").mkdir(parents=True)
    for name in manifests:
        (repo / name).write_text("")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls"
    deptry = FIX / "py" / "deptry-output.json"
    _fake(
        bindir,
        "deptry",
        f'echo "deptry $*" >> {log}\ncp {deptry} "$3"\nexit 1\n',
    )
    _fake(
        bindir,
        "pip-audit",
        f'echo "pip-audit $*" >> {log}\n'
        f"cat {FIX / 'py' / 'pip-audit-output.json'}\nexit 1\n",
    )
    _fake(
        bindir,
        "uv",
        f'echo "uv $*" >> {log}\n'
        'if [ "$1" = export ]; then eval "out=\\${$#}"; '
        f'cp {FIX / "py" / "uv-export.txt"} "$out"; exit 0; fi\n'
        f"cat {FIX / 'py' / 'pip-outdated.json'}\n",
    )
    return repo, str(bindir), log


def _rows_by_tool(rows):
    return sorted((r["category"], r["summary"].split("'")[1]) for r in rows)


_PY_ROWS = sorted(
    [
        ("unused-dependency", "pyyaml"),
        ("undeclared-dependency", "numpy"),
        ("vulnerable-dependency", "requests"),
        ("outdated-dependency", "chardet"),
    ]
)


def test_a_uv_lock_repo_audits_its_exported_pins_without_a_venv_build(tmp_path):
    repo, bindir, log = _python_repo(tmp_path, "pyproject.toml", "uv.lock")
    rows = run_audit(str(repo), path=bindir)
    assert _rows_by_tool(rows) == _PY_ROWS
    calls = log.read_text().splitlines()
    (export,) = [c for c in calls if c.startswith("uv export")]
    exported = export.split()[-1]
    (audit,) = [c for c in calls if c.startswith("pip-audit")]
    assert audit.startswith(f"pip-audit -r {exported} --no-deps --disable-pip ")
    assert (
        f"uv pip list --outdated --no-offline --format json --python {repo}/.venv"
        in calls
    )


def test_a_requirements_txt_only_repo_audits_that_file(tmp_path):
    repo, bindir, log = _python_repo(tmp_path, "requirements.txt")
    rows = run_audit(str(repo), path=bindir)
    assert _rows_by_tool(rows) == _PY_ROWS
    assert {
        r["file"]
        for r in rows
        if r["category"] in ("vulnerable-dependency", "outdated-dependency")
    } == {"requirements.txt"}
    calls = log.read_text().splitlines()
    assert not [c for c in calls if c.startswith("uv export")]
    (audit,) = [c for c in calls if c.startswith("pip-audit")]
    assert audit.startswith(
        f"pip-audit -r {repo}/requirements.txt --no-deps --disable-pip "
    )


def test_a_repo_with_no_lock_or_requirements_fails_naming_both(tmp_path):
    repo, bindir, _ = _python_repo(tmp_path, "pyproject.toml")
    with pytest.raises(ToolFailed, match=r"needs a uv\.lock or requirements\.txt"):
        run_audit(str(repo), path=bindir)


def test_a_repo_with_no_venv_keeps_its_rows_and_says_outdated_was_not_checked(
    tmp_path,
):
    repo, bindir, _ = _python_repo(tmp_path, "requirements.txt")
    (repo / ".venv").rmdir()
    rows = run_audit(str(repo), path=bindir)
    not_checked = [
        r for r in rows if "not checked for major-version lag" in r["summary"]
    ]
    assert len(not_checked) == 1, rows
    assert any(r["category"] == "unused-dependency" for r in rows), rows


def test_deptry_writing_no_json_output_fails_rather_than_no_findings(tmp_path):
    repo, bindir, _ = _python_repo(tmp_path, "requirements.txt")
    _fake(tmp_path / "bin", "deptry", "exit 0\n")
    with pytest.raises(ToolFailed, match="deptry wrote no --json-output file"):
        run_audit(str(repo), path=bindir)


def test_a_repo_with_no_manifest_fails_rather_than_returning_no_findings(tmp_path):
    with pytest.raises(
        ToolFailed, match=r"no pyproject\.toml, requirements\.txt or package\.json"
    ):
        run_audit(str(tmp_path), path=os.environ["PATH"])


def test_cli_exits_non_zero_with_no_stdout_when_a_tool_is_missing(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    r = subprocess.run(
        [sys.executable, str(HERE / "audit.py"), "--run", str(tmp_path)],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": str(tmp_path / "empty"),
            "DEPTRY_BIN": str(tmp_path / "empty" / "deptry"),
        },
    )
    assert r.returncode == 2 and r.stdout == "", r.stdout + r.stderr
    assert "deptry" in r.stderr
    assert "uv sync" in r.stderr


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


def test_python_tools_default_to_the_skills_pinned_copies(monkeypatch):
    """With no `path` override deptry and pip-audit are looked up under the
    skills repo's `.venv/bin`, never on PATH (#3270)."""
    import audit

    monkeypatch.delenv("DEPTRY_BIN", raising=False)
    monkeypatch.delenv("PIP_AUDIT_BIN", raising=False)
    for name, var in (("deptry", "DEPTRY_BIN"), ("pip-audit", "PIP_AUDIT_BIN")):
        found = audit._pinned(name, var, None)
        assert found.endswith(f"/.venv/bin/{name}")
        assert audit._pinned(name, var, "/x") == name


def test_run_python_starts_the_pinned_deptry_and_pip_audit(tmp_path, monkeypatch):
    """The call site, not just `_pinned`: with no `path`, `_run_python` hands
    `run_tool` the skills repo's `.venv/bin` copies (#3270)."""
    import audit

    monkeypatch.delenv("DEPTRY_BIN", raising=False)
    monkeypatch.delenv("PIP_AUDIT_BIN", raising=False)
    started = []

    def stop(name, *_args, **_kw):
        started.append(name)
        raise ToolFailed("stop")

    monkeypatch.setattr(audit, "run_tool", stop)
    (tmp_path / "pyproject.toml").write_text("[project]\nname='x'\n")
    with pytest.raises(ToolFailed):
        audit._run_python(str(tmp_path), None)
    assert started and started[0].endswith("/.venv/bin/deptry")
