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


# --- JavaScript: the pinned TypeScript compiler in check-JS mode (#2075) ---

JS_TYPED = os.path.join(FIX, "js-typed")
JS_UNTYPED = os.path.join(FIX, "js-untyped")


def _tsc():
    tsc = os.path.join(os.path.dirname(HERE), "node_modules", ".bin", "tsc")
    if not os.path.exists(tsc):
        subprocess.run(["npm", "ci", "--silent", "--ignore-scripts"], cwd=os.path.dirname(HERE), check=True)
    return tsc


def _key(root):
    with open(os.path.join(root, "answer-key.json"), encoding="utf-8") as f:
        return sorted(tuple(x) for x in json.load(f)["mechanical"])


def _got(rows):
    out = []
    for r in rows:
        name = r["summary"].split("'")[1] if r["category"] == "implicit-any" else None
        out.append((r["file"], r["line"], r["category"]) + ((name,) if name else ()))
    return sorted(out)


def test_real_compiler_on_the_typed_fixture_matches_the_answer_key():
    """Explicit `any` from the JSDoc, implicit-any from the real compiler,
    exported functions only: `internal` is implicit-any too and is not a row."""
    assert _got(audit.scan_js(JS_TYPED, tsc_bin=_tsc())) == _key(JS_TYPED)


def test_a_repo_with_no_jsdoc_types_gets_one_summary_finding():
    rows = audit.scan_js(JS_UNTYPED, tsc_bin=_tsc())
    assert _got(rows) == _key(JS_UNTYPED)
    assert rows[0]["extra"]["parameters"] == 3  # a, b and name: what the one row stands for


def test_a_missing_tool_fails_the_audit_rather_than_returning_no_findings(tmp_path):
    with pytest.raises(audit.TscFailed, match="npm ci"):
        audit.scan_js(JS_TYPED, tsc_bin=str(tmp_path / "no-such-tsc"))


def test_a_crashing_tool_fails_the_audit_rather_than_returning_no_findings(tmp_path):
    broken = tmp_path / "tsc"
    broken.write_text("#!/bin/sh\necho 'boom' >&2\nexit 3\n")
    broken.chmod(0o755)
    with pytest.raises(audit.TscFailed, match="boom"):
        audit.scan_js(JS_TYPED, tsc_bin=str(broken))


def test_a_failure_exit_with_no_report_is_a_failed_audit(tmp_path):
    """exit 1 is tsc's "I reported errors"; with no error line it reported nothing."""
    liar = tmp_path / "tsc"
    liar.write_text("#!/bin/sh\nexit 1\n")
    liar.chmod(0o755)
    with pytest.raises(audit.TscFailed):
        audit.scan_js(JS_TYPED, tsc_bin=str(liar))


def test_cli_exits_non_zero_when_the_tool_fails(tmp_path):
    r = subprocess.run([sys.executable, os.path.join(HERE, "audit.py"), "--js", JS_TYPED],
                       capture_output=True, text=True, env={**os.environ, "TSC_BIN": str(tmp_path / "missing")})
    assert r.returncode != 0 and r.stdout == "", r.stdout + r.stderr


def test_a_scope_with_no_javascript_has_no_findings(tmp_path):
    """No JS files means tsc is never needed: nothing to fail on."""
    (tmp_path / "a.py").write_text("x = 1\n")
    assert audit.scan_js(str(tmp_path), tsc_bin="x") == []
