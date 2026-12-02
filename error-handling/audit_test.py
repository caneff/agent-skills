"""Tests for error-handling's ruff+bandit merge."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import parse_findings

HERE = Path(__file__).resolve().parent
AUDIT_PY = str(HERE / "audit.py")

BLE = "Do not catch blind exception: `Exception`"
RUFF = json.dumps(
    [
        {
            "filename": "sample.py",
            "location": {"row": 14},
            "code": "BLE001",
            "message": BLE,
        },
        {
            "filename": "sample.py",
            "location": {"row": 23},
            "code": "SIM105",
            "message": "Use `contextlib.suppress(Exception)` instead of `try`-`except`-`pass`",
        },
        {
            "filename": "sample.py",
            "location": {"row": 25},
            "code": "BLE001",
            "message": BLE,
        },
    ]
)
BANDIT = json.dumps(
    {
        "results": [
            {
                "filename": "sample.py",
                "line_number": line,
                "test_id": "B110",
                "issue_text": "Try, Except, Pass detected.",
            }
            for line in (14, 25)
        ]
    }
)


@pytest.fixture(scope="module")
def rows():
    return parse_findings(RUFF, BANDIT)


def test_three_lines_three_rows(rows):
    assert sorted(r["line"] for r in rows) == [14, 23, 25]
    assert all(r["failure"] == "" for r in rows)


@pytest.mark.parametrize(
    "line,category,codes",
    [
        (14, "bare-except", ["B110", "BLE001"]),  # ruff BLE001 + bandit B110 merge
        (23, "try-except-pass", ["SIM105"]),  # ruff only
        (25, "bare-except", ["B110", "BLE001"]),
    ],
)
def test_row_per_line(rows, line, category, codes):
    row = next(r for r in rows if r["line"] == line)
    assert row["category"] == category
    assert row["extra"]["codes"] == codes


def test_bare_except_is_a_fix(rows):
    assert next(r for r in rows if r["line"] == 14)["bucket"] == "fix"


def test_empty_inputs_are_no_rows():
    assert parse_findings(json.dumps([]), json.dumps({"results": []})) == []


def _run(script, scope, **env):
    clean = {k: v for k, v in os.environ.items() if not k.endswith("_BIN")}
    return subprocess.run(
        [sys.executable, script, "--run", str(scope)],
        capture_output=True,
        text=True,
        env=dict(clean, **env),
    )


def test_run_over_the_fixture_with_the_installed_tools():
    """`--run` drives the lockfile's ruff and bandit and merges their rows:
    the answer key's three lines."""
    r = _run(AUDIT_PY, HERE / "fixtures" / "sample.py")
    assert r.returncode == 0, r.stderr
    rows = [json.loads(line) for line in r.stdout.splitlines()]
    assert [(row["line"], row["extra"]["codes"]) for row in rows] == [
        (14, ["B110", "BLE001"]),
        (23, ["SIM105"]),
        (25, ["B110", "BLE001"]),
    ]


@pytest.mark.parametrize("tool", ["ruff", "bandit"])
def test_a_tool_that_is_not_installed_names_uv_sync(tmp_path, tool):
    """The audit copied to a skills root with nothing installed is
    INCONCLUSIVE naming the install, and a same-named program on PATH does
    not run."""
    skills = HERE.parent
    for rel in (
        "error-handling/audit.py",
        "all-audits/harness/auditlib.py",
        "common/shellcmd.py",
    ):
        (tmp_path / "skills" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(skills / rel, tmp_path / "skills" / rel)
    path_dir = tmp_path / "path"
    path_dir.mkdir()
    for name in ("ruff", "bandit", "uvx"):
        (path_dir / name).write_text(f'#!/bin/sh\necho ran > "{tmp_path}/ran"\n')
        (path_dir / name).chmod(0o755)
    other = {"ruff": "BANDIT_BIN", "bandit": "RUFF_BIN"}[tool]
    stub = tmp_path / "quiet"
    stub.write_text(
        '#!/bin/sh\necho \'{"results": [], "errors": []}\'\n'
        if tool == "ruff"
        else "#!/bin/sh\necho '[]'\n"
    )
    stub.chmod(0o755)
    r = _run(
        str(tmp_path / "skills" / "error-handling" / "audit.py"),
        path_dir,
        PATH=str(path_dir),
        **{other: str(stub)},
    )
    assert (r.returncode, r.stdout) == (3, ""), (r.returncode, r.stdout, r.stderr)
    assert f"{tool} is not installed" in r.stderr, r.stderr
    assert f"`uv sync` in {tmp_path / 'skills'}" in r.stderr, r.stderr
    assert not (tmp_path / "ran").exists(), "a program from PATH ran"


@pytest.mark.parametrize(
    ("variable", "body", "said"),
    [
        ("RUFF_BIN", "echo boom >&2; exit 2", "ruff exited 2: boom"),
        ("RUFF_BIN", "echo nonsense", "ruff's output is not its JSON"),
        ("BANDIT_BIN", "echo boom >&2; exit 2", "bandit exited 2: boom"),
        ("BANDIT_BIN", "exit 0", "bandit's output is not its JSON"),
    ],
)
def test_a_tool_that_fails_is_never_no_findings(tmp_path, variable, body, said):
    stub = tmp_path / "stub"
    stub.write_text(f"#!/bin/sh\n{body}\n")
    stub.chmod(0o755)
    r = _run(AUDIT_PY, HERE / "fixtures" / "sample.py", **{variable: str(stub)})
    assert (r.returncode, r.stdout) == (3, ""), (r.returncode, r.stdout, r.stderr)
    assert "INCONCLUSIVE" in r.stderr and said in r.stderr, r.stderr


def test_a_scope_that_does_not_exist_is_inconclusive(tmp_path):
    r = _run(AUDIT_PY, tmp_path / "gone")
    assert (r.returncode, r.stdout) == (3, ""), (r.returncode, r.stdout, r.stderr)
    assert "no such scope" in r.stderr, r.stderr
