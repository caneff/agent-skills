"""Tests for type-tightness's suppression scan, against the fixture answer key."""
import json
import os
import subprocess
import sys
import tokenize

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audit  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
KEY = json.load(open(os.path.join(FIX, "answer-key.json"), encoding="utf-8"))
LANG = {".py": "py", ".sh": "sh", ".js": "js"}


def _scan(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return audit.scan_text(f.read(), LANG[os.path.splitext(name)[1]], name)


@pytest.mark.parametrize("name", sorted(KEY))
def test_fixture_matches_answer_key(name):
    got = sorted((r["line"], r["category"]) for r in _scan(name))
    assert got == sorted(map(tuple, KEY[name]))


def test_no_code_is_the_higher_severity():
    rows = {r["line"]: r for r in _scan("suppressions.py")}
    assert rows[3]["extra"]["severity"] == "high"
    assert rows[4]["extra"]["severity"] == "normal"


def test_every_row_is_justify_bucket():
    assert {r["bucket"] for n in KEY for r in _scan(n)} == {"justify"}


def test_directive_inside_a_string_is_not_a_suppression():
    assert audit.scan_text('s = "# type: ignore"\n', "py") == []


def test_reason_on_line_above_counts():
    assert audit.scan_text("# why\nx = 1  # type: ignore[a]\n", "py") == []


def test_shebang_is_not_a_reason():
    assert len(audit.scan_text("#!/bin/sh\n# shellcheck disable=SC1\n", "sh")) == 1


def test_untokenizable_python_fails_loud():
    with pytest.raises(tokenize.TokenError):
        audit.scan_text('x = """unterminated\n', "py")


def test_scan_repo_outside_git_walks_the_folder_and_skips_fixtures(tmp_path):
    (tmp_path / "a.py").write_text("x = 1  # noqa\n")
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "b.py").write_text("x = 1  # noqa\n")
    rows = audit.scan_repo(str(tmp_path))
    assert [r["file"] for r in rows] == ["a.py"]


def test_scan_repo_reports_git_failure_instead_of_empty(monkeypatch, tmp_path):
    def boom(root):
        raise RuntimeError("git ls-files failed")
    monkeypatch.setattr(audit.auditlib, "tracked_source", boom)
    with pytest.raises(RuntimeError):
        audit.scan_repo(str(tmp_path))


def test_cli_exits_nonzero_on_unknown_extension(tmp_path):
    p = tmp_path / "x.rb"
    p.write_text("x\n")
    r = subprocess.run([sys.executable, os.path.join(HERE, "audit.py"), "--file", str(p)], capture_output=True)
    assert r.returncode == 2
