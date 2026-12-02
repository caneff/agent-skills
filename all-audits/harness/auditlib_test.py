"""Tests for auditlib (#1744; were `auditlib.py`'s `_selfcheck`).

The excluded-dirs drift check had never run before this file: `auditlib.py`
carried no `audit.py` name, so `tests/all.sh` never found its `--selfcheck`.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import auditlib


def test_finding_failure_defaults_empty():
    assert auditlib.finding("cut", "a.py", 1, "x", "s")["failure"] == ""


def test_finding_extra_is_kept():
    assert auditlib.finding("cut", "a.py", 1, "x", "s", foo=1)["extra"] == {"foo": 1}


def test_walk_source_prunes_excluded_dirs(tmp_path):
    (tmp_path / "vendor").mkdir()
    (tmp_path / "pkg").mkdir()
    (tmp_path / "vendor" / "skip.py").write_text("")
    (tmp_path / "pkg" / "keep.py").write_text("")
    assert auditlib.walk_source(str(tmp_path)) == ["pkg/keep.py"]


def test_excluded_dirs_json_mirror_is_not_stale():
    mirror = Path(__file__).parent / "excluded-dirs.json"
    with mirror.open(encoding="utf-8") as f:
        assert set(json.load(f)) == auditlib.EXCLUDED_DIRS, (
            "excluded-dirs.json is stale: re-run "
            "`python3 auditlib.py --write-json-mirror excluded-dirs.json`"
        )


def test_run_cli_has_no_selfcheck_flag(tmp_path, capsys):
    """`--selfcheck` is an ordinary file argument now: it is read, not special-cased."""
    with pytest.raises(FileNotFoundError):
        auditlib.run_cli(["audit.py", "--selfcheck"], lambda text: [])


def test_run_cli_prints_one_json_line_per_row(tmp_path, capsys):
    path = tmp_path / "in.txt"
    path.write_text("abc", encoding="utf-8")
    auditlib.run_cli(["audit.py", str(path)], lambda text: [{"n": len(text)}, {"n": 0}])
    assert capsys.readouterr().out.splitlines() == ['{"n": 3}', '{"n": 0}']


def _git_repo(path, *files):
    """`git init` `path` and track `files` (created empty)."""
    env = auditlib.shellcmd.scrubbed_env()
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True, env=env)
    for f in files:
        (path / f).parent.mkdir(parents=True, exist_ok=True)
        (path / f).write_text("")
    if files:
        subprocess.run(["git", "-C", str(path), "add", *files], check=True, env=env)


def test_not_applicable_names_the_language_found(tmp_path):
    _git_repo(tmp_path, "src/a.js", "b.mjs")
    assert auditlib.not_applicable(str(tmp_path)) == "JavaScript"


def test_not_applicable_judges_against_the_languages_given(tmp_path):
    """An audit's language list decides: a JS repo is applicable to a JS-covering
    audit, and a Python-only repo is not applicable to a JS-only one."""
    _git_repo(tmp_path, "a.js")
    assert auditlib.not_applicable(str(tmp_path), ["Python", "JavaScript"]) is None
    assert auditlib.not_applicable(str(tmp_path), ["Python"]) == "JavaScript"
    py = tmp_path / "py"
    py.mkdir()
    _git_repo(py, "a.py")
    assert auditlib.not_applicable(str(py), ["JavaScript"]) == "Python"


def test_not_applicable_is_none_with_python_source(tmp_path):
    _git_repo(tmp_path, "a.js", "b.py")
    assert auditlib.not_applicable(str(tmp_path)) is None


def test_not_applicable_ignores_vendored_python_and_unknown_languages(tmp_path):
    _git_repo(tmp_path, "node_modules/dep.py", "a.js")
    assert auditlib.not_applicable(str(tmp_path)) == "JavaScript"
    empty = tmp_path / "empty"
    empty.mkdir()
    _git_repo(empty, "notes.txt")
    assert auditlib.not_applicable(str(empty)) is None, (
        "no recognised language: nothing to call not applicable"
    )


def test_not_applicable_reads_tracked_files_only(tmp_path):
    """#1751 says "no tracked Python source": an untracked stray `.py` does not
    make a JavaScript repo applicable, and untracked `.js` (a report folder's
    assets) does not make a Python-less repo read as JavaScript."""
    _git_repo(tmp_path, "app.js")
    (tmp_path / "stray.py").write_text("")
    assert auditlib.not_applicable(str(tmp_path)) == "JavaScript"
    bare = tmp_path / "bare"
    bare.mkdir()
    _git_repo(bare, "README.md")
    (bare / "out").mkdir()
    (bare / "out" / "base.js").write_text("")
    assert auditlib.not_applicable(str(bare)) is None


def test_not_applicable_walks_a_folder_outside_git(tmp_path):
    (tmp_path / "a.js").write_text("")
    assert auditlib.not_applicable(str(tmp_path)) == "JavaScript"


def _applicable_cli(path, *extra):
    return subprocess.run(
        [
            sys.executable,
            str(Path(__file__).parent / "auditlib.py"),
            "--applicable",
            str(path),
            *extra,
        ],
        capture_output=True,
        text=True,
    )


def test_applicable_cli_takes_the_audits_language_list(tmp_path):
    """dead-code reads Python and JavaScript: a JS-only repo is applicable to it."""
    _git_repo(tmp_path, "index.js")
    r = _applicable_cli(tmp_path, "--languages", "Python,JavaScript")
    assert (r.returncode, r.stdout.strip()) == (0, "applicable"), r.stdout + r.stderr
    r = _applicable_cli(tmp_path, "--languages", "Python")
    assert (r.returncode, r.stdout.strip()) == (3, "not applicable: JavaScript"), (
        r.stdout + r.stderr
    )


def test_applicable_cli_exits_3_naming_the_language(tmp_path):
    """The one step-0 command of the audits that list their languages."""
    _git_repo(tmp_path, "index.js")
    r = _applicable_cli(tmp_path)
    assert (r.returncode, r.stdout.strip()) == (3, "not applicable: JavaScript"), (
        r.stdout + r.stderr
    )


def test_applicable_cli_exits_0_with_python_source(tmp_path):
    _git_repo(tmp_path, "a.py")
    r = _applicable_cli(tmp_path)
    assert (r.returncode, r.stdout.strip()) == (0, "applicable"), r.stdout + r.stderr


def test_run_cli_takes_applicable_as_a_file_argument(tmp_path):
    """Only the audits that list their languages answer "not applicable", through
    auditlib.py's own main; run_cli serves every parser, JS-capable ones too."""
    with pytest.raises(FileNotFoundError):
        auditlib.run_cli(
            ["audit.py", "--applicable", str(tmp_path / "nowhere")],
            lambda text: [],
            nargs=2,
        )


class _Failed(RuntimeError):
    pass


def test_the_lockfile_tool_missing_names_npm_ci(tmp_path, monkeypatch):
    monkeypatch.setattr(auditlib, "SKILLS_ROOT", str(tmp_path))
    monkeypatch.delenv("SOME_BIN", raising=False)
    path = auditlib.node_tool("knip", "SOME_BIN")
    assert path == str(tmp_path / "node_modules" / ".bin" / "knip")
    with pytest.raises(_Failed, match=r"knip is not installed .*run `npm ci`"):
        auditlib.run_tool(path, [], str(tmp_path), _Failed)


def test_an_override_that_cannot_start_names_the_os_error_and_not_npm_ci(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SOME_BIN", str(tmp_path / "elsewhere"))
    with pytest.raises(_Failed, match=r"could not start: .*No such file") as exc:
        auditlib.run_tool(
            auditlib.node_tool("knip", "SOME_BIN"), [], str(tmp_path), _Failed
        )
    assert "npm ci" not in str(exc.value)


def test_an_extensionless_shell_script_counts_as_shell(tmp_path):
    """A repo of shebang scripts and JavaScript is applicable to an audit
    that lists Shell, and a JS-only repo is not."""
    _git_repo(tmp_path, "app.js")
    assert auditlib.not_applicable(str(tmp_path), ["Python", "Shell"]) == "JavaScript"
    (tmp_path / "deploy").write_text("#!/usr/bin/env bash\nset -e\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "deploy"], check=True)
    assert auditlib.not_applicable(str(tmp_path), ["Python", "Shell"]) is None


def test_tracked_source_keeps_dot_dirs_that_hold_tracked_source(tmp_path):
    """`.github/scripts` and `.claude/hooks` are executed code (#2162); a
    tracked file under `.venv`, an excluded dir, stays dropped."""
    _git_repo(
        tmp_path,
        ".github/scripts/x.sh",
        ".claude/hooks/h.py",
        ".venv/lib/z.py",
        "pkg/keep.py",
    )
    assert auditlib.tracked_source(str(tmp_path)) == [
        ".claude/hooks/h.py",
        ".github/scripts/x.sh",
        "pkg/keep.py",
    ]


def test_not_applicable_sees_shell_under_github_scripts(tmp_path):
    """A repo whose only shell is `.github/scripts/*.sh` is applicable to a
    Shell audit, not "not applicable: JavaScript" (#2162)."""
    _git_repo(tmp_path, "app.js", ".github/scripts/x.sh")
    assert auditlib.not_applicable(str(tmp_path), ["Python", "Shell"]) is None
    assert auditlib.not_applicable(str(tmp_path), ["Python"]) == "JavaScript"


def test_walk_source_keeps_github_and_claude_but_prunes_other_dot_dirs(tmp_path):
    for rel in (".github/scripts/x.sh", ".claude/hooks/y.sh", ".cache/z.sh", "a.sh"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    assert auditlib.walk_source(str(tmp_path), ".sh") == [
        ".claude/hooks/y.sh",
        ".github/scripts/x.sh",
        "a.sh",
    ]


def test_the_lockfile_tool_that_exists_but_cannot_start_is_not_called_missing(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(auditlib, "SKILLS_ROOT", str(tmp_path))
    monkeypatch.delenv("SOME_BIN", raising=False)
    path = Path(auditlib.node_tool("knip", "SOME_BIN"))
    path.parent.mkdir(parents=True)
    path.write_text("not executable\n")
    with pytest.raises(_Failed, match=r"knip at .* could not start") as exc:
        auditlib.run_tool(str(path), [], str(tmp_path), _Failed)
    assert "npm ci" not in str(exc.value)
