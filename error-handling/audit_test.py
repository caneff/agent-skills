"""Tests for error-handling's ruff rows, one per handler."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
from audit import parse_findings
from audit_copy import copy_audit

HERE = Path(__file__).resolve().parent
AUDIT_PY = str(HERE / "audit.py")

BLE = "Do not catch blind exception: `Exception`"


def hit(code, row, end=None, message="m"):
    item = {
        "filename": "sample.py",
        "location": {"row": row},
        "code": code,
        "message": message,
    }
    if end:
        item["end_location"] = {"row": end}
    return item


# `except Exception: pass` as ruff reports it: SIM105 on the `try` line
# (spanning the statement), BLE001 and S110 on the `except` line.
RUFF = json.dumps(
    [
        hit("BLE001", 14, message=BLE),
        hit("S110", 14),
        hit("SIM105", 10, end=16),
        hit("BLE001", 25, message=BLE),
        hit("S110", 25),
    ]
)


@pytest.fixture(scope="module")
def rows():
    return parse_findings(RUFF)


def test_one_row_per_handler_not_one_per_rule(rows):
    assert [r["line"] for r in rows] == [14, 25]
    assert all(r["failure"] == "" for r in rows)
    assert rows[0]["extra"]["codes"] == ["BLE001", "S110", "SIM105"]


def test_swallowed_exception_is_a_fix(rows):
    assert rows[0]["bucket"] == "fix" and rows[0]["category"] == "bare-except"


def test_sim105_alone_keeps_its_try_line():
    rows = parse_findings(json.dumps([hit("SIM105", 9, end=12)]))
    assert [(r["line"], r["category"]) for r in rows] == [(9, "try-except-pass")]


def test_two_handlers_on_one_try_are_two_rows():
    rows = parse_findings(json.dumps([hit("S110", 5), hit("S112", 8)]))
    assert [(r["line"], r["category"]) for r in rows] == [
        (5, "try-except-pass"),
        (8, "try-except-continue"),
    ]


def test_a_wrapped_except_is_one_row():
    """S110 at the `except` line, BLE001 at the name on a later line."""
    rows = parse_findings(
        json.dumps([hit("SIM105", 1, end=6), hit("S110", 3, end=6), hit("BLE001", 4)])
    )
    assert [(r["line"], r["extra"]["codes"]) for r in rows] == [
        (3, ["BLE001", "S110", "SIM105"])
    ]


def test_a_raise_without_from_stays_its_own_row():
    rows = parse_findings(json.dumps([hit("BLE001", 3), hit("B904", 5)]))
    assert [(r["line"], r["category"]) for r in rows] == [
        (3, "bare-except"),
        (5, "raise-without-from"),
    ]


def test_a_bare_except_without_a_type_is_a_bare_except_row():
    rows = parse_findings(json.dumps([hit("E722", 4)]))
    assert [(r["line"], r["category"]) for r in rows] == [(4, "bare-except")]


def test_empty_input_is_no_rows():
    assert parse_findings(json.dumps([])) == []


def test_a_rule_outside_the_selection_is_no_row():
    assert parse_findings(json.dumps([hit("TRY003", 3)])) == []


def _run(script, scope, **env):
    clean = {k: v for k, v in os.environ.items() if not k.endswith("_BIN")}
    return subprocess.run(
        [sys.executable, script, "--run", str(scope)],
        capture_output=True,
        text=True,
        env=dict(clean, **env),
    )


def test_run_over_the_fixture_with_the_installed_tool():
    """`--run` drives the lockfile's ruff: one row per handler, the answer
    key's two lines."""
    r = _run(AUDIT_PY, HERE / "fixtures" / "sample.py")
    assert r.returncode == 0, r.stderr
    rows = [json.loads(line) for line in r.stdout.splitlines()]
    assert [(row["line"], row["extra"]["codes"]) for row in rows] == [
        (14, ["BLE001", "S110"]),
        (25, ["BLE001", "S110", "SIM105"]),
    ]


def _run_source(tmp_path, source):
    (tmp_path / "x.py").write_text(source)
    r = _run(AUDIT_PY, tmp_path)
    assert r.returncode == 0, r.stderr
    return [json.loads(line) for line in r.stdout.splitlines()]


def test_a_bare_except_returning_none_is_one_row(tmp_path):
    rows = _run_source(
        tmp_path, "def f():\n    try:\n        a()\n    except:\n        return None\n"
    )
    assert [(x["line"], x["extra"]["codes"]) for x in rows] == [(4, ["E722"])]


def test_an_except_exception_pass_is_one_row_not_three(tmp_path):
    rows = _run_source(tmp_path, "try:\n    a()\nexcept Exception:\n    pass\n")
    assert [(x["line"], x["extra"]["codes"]) for x in rows] == [
        (3, ["BLE001", "S110", "SIM105"])
    ]


def test_a_continue_in_a_handler_is_a_try_except_continue_row(tmp_path):
    rows = _run_source(
        tmp_path,
        "for x in y:\n    try:\n        a()\n    except Exception:\n        continue\n",
    )
    assert [(x["line"], x["category"], x["extra"]["codes"]) for x in rows] == [
        (4, "bare-except", ["BLE001", "S112"])
    ]


def test_a_wrapped_except_runs_to_one_row(tmp_path):
    rows = _run_source(
        tmp_path,
        "try:\n    a()\nexcept (ValueError,\n        Exception,\n        ):\n    pass\n",
    )
    assert [x["line"] for x in rows] == [3], rows


def test_a_long_message_at_a_raise_is_no_row(tmp_path):
    assert _run_source(tmp_path, 'raise ValueError("a long message " * 9)\n') == []


def test_two_handlers_on_one_try_run_to_two_rows(tmp_path):
    rows = _run_source(
        tmp_path,
        "try:\n    a()\nexcept Exception:\n    pass\nexcept:\n    pass\n",
    )
    assert [x["line"] for x in rows] == [3, 5], rows


def test_a_tool_that_is_not_installed_names_uv_sync(tmp_path):
    """The audit copied to a skills root with nothing installed is
    INCONCLUSIVE naming the install, and a same-named program on PATH does
    not run."""
    script = copy_audit(tmp_path / "skills", "error-handling/audit.py")
    path_dir = tmp_path / "path"
    path_dir.mkdir()
    for name in ("ruff", "uvx"):
        (path_dir / name).write_text(f'#!/bin/sh\necho ran > "{tmp_path}/ran"\n')
        (path_dir / name).chmod(0o755)
    r = _run(script, path_dir, PATH=str(path_dir))
    assert (r.returncode, r.stdout) == (3, ""), (r.returncode, r.stdout, r.stderr)
    assert "ruff is not installed" in r.stderr, r.stderr
    assert f"`uv sync` in {tmp_path / 'skills'}" in r.stderr, r.stderr
    assert not (tmp_path / "ran").exists(), "a program from PATH ran"


@pytest.mark.parametrize(
    ("variable", "body", "said"),
    [
        ("RUFF_BIN", "echo boom >&2; exit 2", "ruff exited 2: boom"),
        ("RUFF_BIN", "echo nonsense", "ruff's output is not its JSON"),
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


def test_a_python_file_ruff_cannot_parse_is_a_row(tmp_path):
    """ruff reports it as `invalid-syntax`: it was not judged, so the run says
    so, one row for the file."""
    (tmp_path / "bad.py").write_text("def (:\n")
    (tmp_path / "ok.py").write_text("A = 1\n")
    r = _run(AUDIT_PY, tmp_path)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(line) for line in r.stdout.splitlines()]
    assert [(Path(x["file"]).name, x["category"], x["bucket"]) for x in rows] == [
        ("bad.py", "unparsed", "unsure")
    ]
    assert rows[0]["line"] == 1 and rows[0]["failure"], rows


def test_a_syntax_error_without_a_code_is_a_row():
    rows = parse_findings(json.dumps([hit(None, 3, message="m")]))
    assert [(x["file"], x["category"], x["failure"]) for x in rows] == [
        ("sample.py", "unparsed", "m")
    ]


def test_skipped_trees_are_directory_names_not_prefixes(tmp_path):
    """`build/`, `vendor/` and `node_modules/` are skipped; `buildtools/` and
    `vendored.py` are read."""
    swallow = "try:\n    a()\nexcept Exception:\n    pass\n"
    for name in (
        "build/x.py",
        "vendor/z.py",
        "node_modules/w.py",
        "buildtools/y.py",
        "vendored.py",
    ):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(swallow)
    r = _run(AUDIT_PY, tmp_path)
    assert r.returncode == 0, r.stderr
    rows = [json.loads(line) for line in r.stdout.splitlines()]
    read = {Path(x["file"]).relative_to(tmp_path).as_posix() for x in rows}
    assert read == {"buildtools/y.py", "vendored.py"}, rows
