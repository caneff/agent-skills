"""Tests for mutation-audit's diff-scoped mode, `diff_mode.py --diff <base>`,
run as the worker runs it: in a small git repo, with the real pinned tools."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import audit
import diff_mode
import fixture_identity

DIFF_MODE = str(Path(__file__).resolve().parent / "diff_mode.py")

# `old` is committed at the base and never changes; `new` is the change. Its
# test calls it through a subprocess and only far from the boundary.
OLD = "def old(n):\n    return n + 100\n"
NEW = OLD + "\n\ndef new(n):\n    return n > 10\n"
TEST = """import subprocess
import sys
from pathlib import Path


def test_new():
    code = "import mod; print(mod.new(50), mod.new(1))"
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parent,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.split() == ["True", "False"]
"""


@pytest.fixture(autouse=True)
def _own_environment(tmp_path_factory, monkeypatch):
    """No git config, tool override or limit of the caller's reaches a run."""
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in list(os.environ):
        overridden = name.startswith("MUTATION_") or name.endswith("_BIN")
        leaked = name.startswith("GIT_") and name != "GIT_CONFIG_NOSYSTEM"
        if overridden or leaked or name == "XDG_CONFIG_HOME":
            monkeypatch.delenv(name)


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
    ).stdout


def _repo(root, base_files, change_files):
    """A repo with `base_files` committed, `change_files` committed on top;
    returns the base commit's sha."""
    _git(root, "init", "-q")
    fixture_identity.configure(str(root), str(root.parent))
    for files, message in ((base_files, "base"), (change_files, "change")):
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD~1").strip()


def _diff(root, base):
    run = subprocess.run(
        [sys.executable, DIFF_MODE, "--diff", base],
        cwd=root,
        capture_output=True,
        text=True,
    )
    rows = [json.loads(line) for line in run.stdout.splitlines()]
    return run, rows


def test_python_mutates_only_the_changed_lines_and_survivors_exit_0(tmp_path):
    base = _repo(tmp_path, {"mod.py": OLD, "mod_test.py": TEST}, {"mod.py": NEW})
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    # `n > 10` -> `n >= 10` survives; nothing on `old`'s line 2 is mutated.
    assert rows, run.stderr
    assert {(r["file"], r["line"]) for r in rows} == {("mod.py", 6)}
    assert any(">=" in r["extra"]["diff"] for r in rows)
    assert rows[0]["extra"]["killed_count"] > 0
    assert rows[0]["extra"]["survived_count"] == len(rows)
    assert "information only" in run.stderr
    # cosmic-ray edits files in place: never the caller's.
    assert _git(tmp_path, "status", "--porcelain") == ""
    assert _git(tmp_path, "worktree", "list").count("\n") == 1


def test_js_mutates_only_the_changed_line(tmp_path):
    old = "export const old = (n) => n > 100;\n"
    test = (
        'import test from "node:test";\n'
        'import assert from "node:assert";\n'
        'import { added, old } from "./m.mjs";\n'
        'test("m", () => {\n'
        "  assert.equal(old(500), true);\n"
        "  assert.equal(added(50), true);\n"
        "  assert.equal(added(1), false);\n"
        "});\n"
    )
    base = _repo(
        tmp_path,
        {"m.mjs": old, "m.test.mjs": "// no test yet\n"},
        {"m.mjs": old + "export const added = (n) => n > 10;\n", "m.test.mjs": test},
    )
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    assert {(r["file"], r["line"]) for r in rows} == {("m.mjs", 2)}, run.stderr
    assert _git(tmp_path, "status", "--porcelain") == ""


def test_a_test_that_is_red_unmutated_is_inconclusive_never_a_clean_score(tmp_path):
    red = "def test_red():\n    assert False\n"
    base = _repo(tmp_path, {"mod.py": OLD, "mod_test.py": red}, {"mod.py": NEW})
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 3, run.stderr
    assert rows == []
    assert "mod.py: INCONCLUSIVE: the unmutated test run" in run.stderr


@pytest.mark.parametrize(
    "base_files,change_files,said",
    [
        ({"mod.py": OLD}, {"mod.py": NEW}, "mod.py: not checked: no sibling test file"),
        (
            {"mod.py": NEW, "mod_test.py": TEST},
            {"mod.py": OLD},
            "mod.py: not checked: the change only deletes lines",
        ),
        (
            {"mod.py": OLD, "mod_test.py": "def test_ok():\n    pass\n"},
            {"mod.py": OLD + "# a note\n"},
            "mod.py: no mutant on the changed lines: nothing was checked",
        ),
        (
            {"m.mjs": "export const a = 1;\n", "m.test.mjs": "// t\n"},
            {"m.mjs": "export const a = 1;\n// a note\n"},
            "m.mjs: no mutant on the changed lines: nothing was checked",
        ),
        (
            {"note.md": "a\n"},
            {"note.md": "b\n"},
            "no .py, .mjs or .js source module changed",
        ),
    ],
)
def test_what_was_not_mutated_is_said(tmp_path, base_files, change_files, said):
    base = _repo(tmp_path, base_files, change_files)
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    assert rows == []
    assert said in run.stderr


def test_the_users_diff_prefix_settings_do_not_filter_every_mutant_away(tmp_path):
    base = _repo(tmp_path, {"mod.py": OLD, "mod_test.py": TEST}, {"mod.py": NEW})
    _git(tmp_path, "config", "diff.mnemonicprefix", "true")
    _git(tmp_path, "config", "diff.noprefix", "true")
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    assert rows, run.stderr


@pytest.mark.parametrize("name", ["mod.py", "extra.py"])
def test_uncommitted_source_is_refused(tmp_path, name):
    base = _repo(tmp_path, {"mod.py": OLD, "mod_test.py": TEST}, {"mod.py": NEW})
    (tmp_path / name).write_text("x = 1\n")
    run, _ = _diff(tmp_path, base)
    assert run.returncode == 3, run.stderr
    assert f"commit first: {name}" in run.stderr


def test_a_base_that_does_not_exist_is_inconclusive(tmp_path):
    _repo(tmp_path, {"mod.py": OLD}, {"mod.py": NEW})
    run, _ = _diff(tmp_path, "no-such-ref")
    assert run.returncode == 3
    assert "git merge-base no-such-ref HEAD failed" in run.stderr


def test_python_is_never_mutated_in_the_callers_checkout(tmp_path):
    repo, seen = tmp_path / "repo", tmp_path / "seen"
    repo.mkdir()
    test = (
        "from pathlib import Path\n\nimport mod\n\n\n"
        "def test_new():\n"
        f"    with open({str(seen)!r}, 'a') as log:\n"
        "        log.write(f'{Path(mod.__file__).parent}\\n')\n"
        "    assert mod.new(50)\n"
    )
    base = _repo(repo, {"mod.py": OLD, "mod_test.py": test}, {"mod.py": NEW})
    run, _ = _diff(repo, base)
    assert run.returncode == 0, run.stderr
    ran_in = set(seen.read_text().splitlines())
    assert ran_in and str(repo.resolve()) not in ran_in


def test_the_repos_installed_dependencies_reach_the_throwaway_worktree(tmp_path):
    test = (
        "from pathlib import Path\n\nimport mod\n\n\n"
        "def test_new():\n"
        "    assert Path('node_modules/dep').exists()\n"
        "    assert Path('.venv/dep').exists()\n"
        "    assert mod.new(50)\n"
    )
    base = _repo(
        tmp_path,
        {"mod.py": OLD, "mod_test.py": test, ".gitignore": "node_modules\n.venv\n"},
        {"mod.py": NEW},
    )
    for folder in ("node_modules", ".venv"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "dep").write_text("")
    run, _ = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    # Removing the worktree removes the links, not what they point at.
    assert (tmp_path / "node_modules" / "dep").exists()
    assert (tmp_path / ".venv" / "dep").exists()


def test_a_terminated_run_leaves_no_worktree_and_no_test_process(tmp_path):
    repo, pids, first = tmp_path / "repo", tmp_path / "pids", tmp_path / "first"
    repo.mkdir()
    # The unmutated run passes at once; a mutant's run, which cosmic-ray puts
    # in its own session, records itself and hangs.
    test = (
        "import os\nimport time\nfrom pathlib import Path\n\nimport mod\n\n\n"
        "def test_new():\n"
        f"    if not Path({str(first)!r}).exists():\n"
        f"        Path({str(first)!r}).touch()\n"
        "        return\n"
        f"    with open({str(pids)!r}, 'a') as log:\n"
        "        log.write(f'{os.getpid()}\\n')\n"
        "    time.sleep(60)\n"
    )
    base = _repo(repo, {"mod.py": OLD, "mod_test.py": test}, {"mod.py": NEW})
    run = subprocess.Popen(
        [sys.executable, DIFF_MODE, "--diff", base],
        cwd=repo,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 30
    while not (pids.exists() and pids.read_text().strip()):
        assert time.monotonic() < deadline, "no mutant's test run started"
        time.sleep(0.05)
    run.terminate()
    # The interrupt itself, not a per-module INCONCLUSIVE that lets it go on.
    assert run.wait(timeout=30) == 128 + signal.SIGTERM
    assert _git(repo, "worktree", "list").count("\n") == 1
    with pytest.raises(ProcessLookupError):
        os.kill(int(pids.read_text().split()[0]), 0)


@pytest.mark.parametrize("key", ["color.diff", "color.ui"])
def test_colored_git_output_does_not_filter_every_mutant_away(tmp_path, key):
    base = _repo(tmp_path, {"mod.py": OLD, "mod_test.py": TEST}, {"mod.py": NEW})
    _git(tmp_path, "config", key, "always")
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    assert rows, run.stderr


def test_a_non_ascii_module_name_is_mutated(tmp_path):
    test = "import café\n\n\ndef test_new():\n    assert café.new(50)\n"
    base = _repo(tmp_path, {"café.py": OLD, "café_test.py": test}, {"café.py": NEW})
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    assert {r["file"] for r in rows} == {"café.py"}, run.stderr


def test_a_changed_line_the_git_filter_skipped_is_inconclusive(tmp_path):
    # git appends a tab to a spaced name, which `cr-filter-git` keeps.
    files = {"sp ace.py": OLD, "sp ace_test.py": "def test_ok():\n    pass\n"}
    base = _repo(tmp_path, files, {"sp ace.py": NEW})
    run, rows = _diff(tmp_path, base)
    assert run.returncode == 3, run.stderr
    assert rows == []
    assert "cr-filter-git skipped a mutant on a changed line" in run.stderr


def test_an_uncommitted_non_ascii_module_is_refused(tmp_path):
    base = _repo(tmp_path, {"mod.py": OLD, "mod_test.py": TEST}, {"mod.py": NEW})
    (tmp_path / "né.py").write_text("x = 1\n")
    run, _ = _diff(tmp_path, base)
    assert run.returncode == 3, run.stderr
    assert "commit first: né.py" in run.stderr


def test_a_changed_module_that_is_never_mutated_is_named(tmp_path):
    base = _repo(tmp_path, {"pkg/__init__.py": OLD}, {"pkg/__init__.py": NEW})
    run, _ = _diff(tmp_path, base)
    assert run.returncode == 0, run.stderr
    assert "pkg/__init__.py: not checked: a test, fixture or __init__" in run.stderr
    assert "no .py, .mjs or .js source module changed" not in run.stderr


def test_a_js_path_stryker_would_read_as_a_pattern_is_inconclusive(tmp_path):
    base = _repo(
        tmp_path,
        {"[id].mjs": "export const a = 1;\n", "[id].test.mjs": "// t\n"},
        {"[id].mjs": "export const a = 2;\n"},
    )
    run, _ = _diff(tmp_path, base)
    assert run.returncode == 3, run.stderr
    assert "Stryker reads it as a pattern" in run.stderr


@pytest.mark.parametrize(
    "result",
    [
        None,
        {"worker_outcome": "exception", "test_outcome": "incompetent"},
        {"worker_outcome": "abnormal", "test_outcome": None},
        {"worker_outcome": "normal", "test_outcome": "incompetent"},
    ],
)
def test_a_mutant_that_was_not_judged_is_never_counted_as_killed(result):
    item = {
        "mutations": [
            {"start_pos": [2, 0], "end_pos": [2, 1], "operator_name": "op",
             "occurrence": 0}
        ]
    }  # fmt: skip
    with pytest.raises(audit.Inconclusive, match="was not judged"):
        diff_mode.judge_dump("m.py", json.dumps([item, result]), [(2, 2)])
