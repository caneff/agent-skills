"""The shellcheck gate (#2068), tested through its seam: `bash tests/all.sh`
(and `--changed <base>`) in a scratch repo that holds the gate's files and the
shell under test.

The scratch repo has no uv project of its own: `CHECK_SHELLCHECK_PROJECT`
points the checker's `uv run --locked` at this checkout, whose lockfile pins
shellcheck-py, so no test downloads a tool. Every red asserts shellcheck's own
message or the checker's, never a bare non-zero exit (defect class 3)."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
import fixture_identity

GATE_FILES = (
    "tests/all.sh",
    "tests/shellcheck.test.sh",
    "tests/check-shellcheck.py",
    "all-audits/harness/auditlib.py",
    "common/shellcmd.py",
)
# SC2066: a double-quoted `for` list runs once. An error-severity finding.
PLANTED = 'for f in "$a $b"; do echo "$f"; done\n'
PLANTED_MESSAGE = "SC2066"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, *fixture_identity.c_args(), "commit", "-qm", message)


def rev(repo):
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    for rel in GATE_FILES:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, repo / rel)
    (repo / "clean.sh").write_text("#!/bin/sh\necho ok\n")
    git(repo, "init", "-q")
    commit(repo, "base")
    return repo


def seam(repo, *args, env=None):
    run_env = {
        **os.environ,
        "TESTS_RUN_DIR": "off",
        "TESTS_JOBS": "1",
        "CHECK_SHELLCHECK_PROJECT": str(ROOT),
    }
    run_env.pop("TESTS_CHANGED_BASE", None)
    run_env.update(env or {})
    r = subprocess.run(
        ["bash", "tests/all.sh", *args],
        cwd=repo,
        env=run_env,
        capture_output=True,
        text=True,
    )
    return r.returncode, r.stdout + r.stderr


def test_a_planted_error_fails_the_seam_with_shellchecks_message(repo):
    (repo / "bad.sh").write_text("#!/bin/bash\n" + PLANTED)
    commit(repo, "plant")
    code, out = seam(repo)
    assert code != 0, out
    assert "FAIL tests/shellcheck.test.sh" in out, out
    assert "bad.sh:2:10: error:" in out and PLANTED_MESSAGE in out, out

    (repo / "bad.sh").write_text("#!/bin/bash\necho ok\n")
    commit(repo, "fix")
    code, out = seam(repo)
    assert code == 0, out
    assert "PASS tests/shellcheck.test.sh" in out, out


def test_a_shebang_script_with_no_sh_suffix_is_checked(repo):
    (repo / "bin").mkdir()
    (repo / "bin" / "tool").write_text("#!/usr/bin/env bash\n" + PLANTED)
    commit(repo, "plant")
    code, out = seam(repo)
    assert code != 0, out
    assert "bin/tool:2:10: error:" in out, out


def test_a_warning_does_not_fail_the_gate(repo):
    # SC2086 (unquoted variable) is a warning-level-or-lower note, not an error.
    (repo / "warn.sh").write_text("#!/bin/bash\necho $1\n")
    commit(repo, "a warning")
    code, out = seam(repo)
    assert code == 0, out
    assert "PASS tests/shellcheck.test.sh" in out, out


def test_an_excluded_directory_is_not_checked(repo):
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "vendored.sh").write_text("#!/bin/bash\n" + PLANTED)
    commit(repo, "vendored")
    code, out = seam(repo)
    assert code == 0, out


def test_the_seam_fails_when_the_project_pins_no_shellcheck(repo, tmp_path):
    bare = tmp_path / "no-shellcheck"
    bare.mkdir()
    (bare / "pyproject.toml").write_text(
        '[project]\nname = "no-shellcheck"\nversion = "0"\nrequires-python = ">=3.12"\n'
        '[tool.uv]\npackage = false\npython-preference = "only-system"\n'
    )
    subprocess.run(
        ["uv", "lock", "--offline", "--project", str(bare)],
        check=True,
        capture_output=True,
    )
    code, out = seam(repo, env={"CHECK_SHELLCHECK_PROJECT": str(bare)})
    assert code != 0, out
    assert "FAIL tests/shellcheck.test.sh" in out, out
    assert "check-shellcheck: shellcheck did not run" in out, out


def test_the_seam_fails_when_uv_is_not_on_path(repo, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in (
        "bash",
        "git",
        "python3",
        "dirname",
        "mktemp",
        "rm",
        "cat",
        "awk",
        "cut",
        "grep",
        "sort",
        "head",
        "tr",
        "wc",
        "nproc",
        "date",
        "mv",
        "touch",
        "sleep",
        "env",
    ):
        (bin_dir / tool).symlink_to(shutil.which(tool))
    code, out = seam(repo, env={"PATH": str(bin_dir)})
    assert code != 0, out
    assert "FAIL tests/shellcheck.test.sh" in out, out
    assert "check-shellcheck: uv is not on PATH, so shellcheck did not run" in out, out


@pytest.fixture
def old_error(repo):
    """An error already on the base, so only a run that checks it goes red."""
    (repo / "old.sh").write_text("#!/bin/bash\n" + PLANTED)
    (repo / "uv.lock").write_text("version = 1\n")
    commit(repo, "an error already on the base")
    return rev(repo)


def test_a_narrowed_run_checks_the_changed_files_only(repo, old_error):
    (repo / "new.sh").write_text("#!/bin/bash\necho ok\n")
    commit(repo, "a clean change")
    code, out = seam(repo, "--changed", old_error)
    assert code == 0, out
    assert "PASS tests/shellcheck.test.sh" in out, out

    (repo / "new.sh").write_text("#!/bin/bash\n" + PLANTED)
    commit(repo, "an error in the change")
    code, out = seam(repo, "--changed", old_error)
    assert code != 0, out
    assert "new.sh:2:10: error:" in out, out
    assert "old.sh" not in out, out


def test_a_change_to_the_lockfile_checks_the_whole_repo(repo, old_error):
    (repo / "uv.lock").write_text("version = 2\n")
    commit(repo, "change the lockfile")
    code, out = seam(repo, "--changed", old_error)
    assert code != 0, out
    assert "check-shellcheck: uv.lock changed: checking the whole repo" in out, out
    assert "old.sh:2:10: error:" in out, out


def test_a_full_run_ignores_an_inherited_base(repo, old_error):
    (repo / "new.sh").write_text("#!/bin/bash\necho ok\n")
    commit(repo, "a clean change")
    code, out = seam(repo, env={"TESTS_CHANGED_BASE": old_error})
    assert code != 0, out
    assert "old.sh:2:10: error:" in out, out
