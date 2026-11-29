"""Tests for type-tightness's suppression scan, against the fixture answer key."""

import json
import os
import shutil
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import audit

FIX = os.path.join(HERE, "fixtures")
KEY = json.loads(Path(FIX, "answer-key.json").read_text(encoding="utf-8"))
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
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "audit.py"), "--file", str(p)],
        capture_output=True,
    )
    assert r.returncode == 2


# --- JavaScript: the pinned TypeScript compiler in check-JS mode (#2075) ---

JS_TYPED = os.path.join(FIX, "js-typed")
JS_UNTYPED = os.path.join(FIX, "js-untyped")


def _tsc():
    repo = os.path.dirname(HERE)
    subprocess.run(
        ["bash", os.path.join(repo, "all-audits", "harness", "node-bootstrap.sh")],
        check=True,
    )
    return os.path.join(repo, "node_modules", ".bin", "tsc")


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
    assert (
        rows[0]["extra"]["parameters"] == 3
    )  # a, b and name: what the one row stands for


def test_a_missing_tool_fails_the_audit_rather_than_returning_no_findings(tmp_path):
    with pytest.raises(audit.TscFailed, match="could not start"):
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
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "audit.py"), "--js", JS_TYPED],
        capture_output=True,
        text=True,
        env={**os.environ, "TSC_BIN": str(tmp_path / "missing")},
    )
    assert r.returncode != 0 and r.stdout == "", r.stdout + r.stderr


def test_a_scope_with_no_javascript_has_no_findings(tmp_path):
    """No JS files means tsc is never needed: nothing to fail on."""
    (tmp_path / "a.py").write_text("x = 1\n")
    assert audit.scan_js(str(tmp_path), tsc_bin="x") == []


def _flagged(text, lang):
    return sorted(
        (r["line"], r["extra"]["suppression"]) for r in audit.scan_text(text, lang, "t")
    )


@pytest.mark.parametrize(
    "line",
    [
        "x = f()  # type: ignore[attr-defined]  # noqa: E501",
        "import os  # noqa: F401  # type: ignore[import]",
    ],
)
def test_a_second_directive_on_one_comment_is_not_the_first_ones_reason(line):
    assert len(_flagged(line + "\n", "py")) == 2


def test_a_reason_after_two_directives_covers_both():
    assert (
        _flagged(
            "x = f()  # type: ignore[attr-defined]  # noqa: E501  # the URL is one token\n",
            "py",
        )
        == []
    )


@pytest.mark.parametrize(
    "text",
    [
        '@pytest.mark.skip(\n    reason="needs a box"\n)\ndef test_a():\n    pass\n',
        '@unittest.skipIf(sys.platform == "win32", "posix only")\ndef test_a():\n    pass\n',
        'def test_a():\n    pytest.xfail("known upstream bug")\n',
        "@pytest.mark.skipif(\n    WIN,\n    reason=WHY,\n)\ndef test_a():\n    pass\n",
    ],
)
def test_a_marker_with_its_reason_in_the_call_is_not_a_finding(text):
    assert _flagged(text, "py") == []


@pytest.mark.parametrize(
    "text",
    [
        "@pytest.mark.skip\ndef test_a():\n    pass\n",
        '@unittest.skipIf(sys.platform == "win32")\ndef test_a():\n    pass\n',
        '@pytest.mark.xfail(reason="")\ndef test_a():\n    pass\n',
    ],
)
def test_a_marker_with_no_reason_is_a_finding(text):
    assert _flagged(text, "py") == [(1, "skip/xfail")]


def test_a_js_skip_whose_name_holds_a_url_is_still_unexplained():
    assert _flagged('it.skip("loads http://x", () => {});\n', "js") == [(1, "skip")]
    assert (
        _flagged('it.skip("loads http://x", () => {}); // flaky on CI, #12\n', "js")
        == []
    )


def test_a_directive_inside_a_js_string_is_not_a_suppression():
    assert _flagged('const s = "// eslint-disable-line";\n', "js") == []


def test_a_scope_reached_through_a_symlink_keeps_its_implicit_any_rows(tmp_path):
    shutil.copytree(JS_UNTYPED, tmp_path / "real")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    real = audit.scan_js(str(tmp_path / "real"), tsc_bin=_tsc())
    linked = audit.scan_js(str(tmp_path / "link"), tsc_bin=_tsc())
    assert _got(linked) == _got(real) == _key(JS_UNTYPED)


def test_functions_exported_away_from_their_declaration_are_exported(tmp_path):
    (tmp_path / "a.mjs").write_text(
        "/** @param {number} n */\nexport function typed(n) { return n; }\n"
        "function listed(a) { return a; }\nconst renamed = (b) => b;\nfunction dflt(c) { return c; }\n"
        "function hidden(d) { return d; }\nexport { listed, renamed as other };\nexport default dflt;\n"
    )
    (tmp_path / "b.cjs").write_text(
        "function viaCjs(e) { return e; }\nmodule.exports = { viaCjs };\n"
    )
    names = sorted(
        r["summary"].split("'")[1]
        for r in audit.scan_js(str(tmp_path), tsc_bin=_tsc())
        if r["category"] == "implicit-any"
    )
    assert names == ["a", "b", "c", "e"]


def test_the_repo_cli_scans_each_tracked_language(tmp_path):
    """`audit.py <repo>`, the command SKILL.md step 3b runs: each file is
    scanned in its own language, so a `.sh` and a `.js` file give their rows."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("import os  # noqa: F401\n")
    (repo / "b.sh").write_text("#!/bin/bash\n# shellcheck disable=SC2086\necho $1\n")
    (repo / "c.js").write_text(
        "// eslint-disable-next-line no-console\nconsole.log(1);\n"
    )
    (repo / "d.bats").write_text('@test "x" {\n  skip\n}\n')
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    r = subprocess.run(
        [sys.executable, os.path.join(HERE, "audit.py"), str(repo)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    got = sorted(
        (row["file"], row["line"], row["extra"]["suppression"])
        for row in map(json.loads, r.stdout.splitlines())
    )
    assert got == [
        ("a.py", 1, "noqa"),
        ("b.sh", 2, "shellcheck disable"),
        ("c.js", 1, "eslint-disable"),
        ("d.bats", 2, "skip"),
    ]
