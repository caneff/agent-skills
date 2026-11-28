"""The lint gate (#2067), tested through its seam: `bash tests/all.sh` (and
`--changed <base>`) in a scratch repo that holds the gate's files, a
`ruff.toml` of its own and the Python under test.

The scratch repo has no uv project of its own: `CHECK_RUFF_PROJECT` points the
checker's `uv run --locked` at this checkout, whose lockfile pins ruff, so no
test downloads a tool. Every red asserts ruff's own message or the checker's,
never a bare non-zero exit (defect class 3)."""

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
    "tests/ruff.test.sh",
    "tests/check-ruff.py",
    "all-audits/harness/auditlib.py",
    "common/shellcmd.py",
)
# The fixture's own config: pyflakes only, so the gate's copied files pass
# whatever this repo's select is, and the planted F821 is the one finding.
RUFF_TOML = '[lint]\nselect = ["F"]\n'


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, *fixture_identity.c_args(), "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    for rel in GATE_FILES:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, repo / rel)
    (repo / "ruff.toml").write_text(RUFF_TOML)
    (repo / "clean.py").write_text("x = 1\n")
    git(repo, "init", "-q")
    commit(repo, "base")
    return repo


def seam(repo, *args, env=None):
    run_env = {
        **os.environ,
        "TESTS_RUN_DIR": "off",
        "TESTS_JOBS": "1",
        "CHECK_RUFF_PROJECT": str(ROOT),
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


def test_a_planted_violation_fails_the_seam_with_ruffs_message(repo):
    (repo / "bad.py").write_text("print(undefined_name)\n")
    commit(repo, "plant")
    code, out = seam(repo)
    assert code != 0, out
    assert "FAIL tests/ruff.test.sh" in out, out
    assert "bad.py:1:7: F821 Undefined name `undefined_name`" in out, out

    (repo / "bad.py").write_text("print(1)\n")
    commit(repo, "fix")
    code, out = seam(repo)
    assert code == 0, out
    assert "PASS tests/ruff.test.sh" in out, out


def test_the_seam_fails_when_the_project_pins_no_ruff(repo, tmp_path):
    bare = tmp_path / "no-ruff"
    bare.mkdir()
    (bare / "pyproject.toml").write_text(
        '[project]\nname = "no-ruff"\nversion = "0"\nrequires-python = ">=3.12"\n'
        '[tool.uv]\npackage = false\npython-preference = "only-system"\n'
    )
    subprocess.run(
        ["uv", "lock", "--offline", "--project", str(bare)],
        check=True,
        capture_output=True,
    )
    code, out = seam(repo, env={"CHECK_RUFF_PROJECT": str(bare)})
    assert code != 0, out
    assert "FAIL tests/ruff.test.sh" in out, out
    assert "check-ruff: ruff did not run" in out, out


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
    assert "FAIL tests/ruff.test.sh" in out, out
    assert "check-ruff: uv is not on PATH, so ruff did not run" in out, out


def rev(repo):
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def old_violation(repo):
    """A violation already on the base, so only a run that lints it goes red."""
    (repo / "old.py").write_text("print(old_name)\n")
    (repo / "uv.lock").write_text("version = 1\n")
    commit(repo, "a violation already on the base")
    return rev(repo)


def test_a_narrowed_run_lints_the_changed_files_only(repo, old_violation):
    (repo / "new.py").write_text("y = 2\n")
    commit(repo, "a clean change")
    code, out = seam(repo, "--changed", old_violation)
    assert code == 0, out
    assert "PASS tests/ruff.test.sh" in out, out

    (repo / "new.py").write_text("print(new_name)\n")
    commit(repo, "a violation in the change")
    code, out = seam(repo, "--changed", old_violation)
    assert code != 0, out
    assert "new.py:1:7: F821 Undefined name `new_name`" in out, out
    assert "old_name" not in out, out


@pytest.mark.parametrize(
    "path, text",
    [
        ("ruff.toml", RUFF_TOML + "# reworded\n"),
        ("uv.lock", "version = 2\n"),
    ],
)
def test_a_change_to_the_config_or_the_lockfile_lints_the_whole_repo(
    repo, old_violation, path, text
):
    (repo / path).write_text(text)
    commit(repo, f"change {path}")
    code, out = seam(repo, "--changed", old_violation)
    assert code != 0, out
    assert f"check-ruff: {path} changed: linting the whole repo" in out, out
    assert "old.py:1:7: F821 Undefined name `old_name`" in out, out


def test_a_full_run_ignores_an_inherited_base(repo, old_violation):
    (repo / "new.py").write_text("y = 2\n")
    commit(repo, "a clean change")
    code, out = seam(repo, env={"TESTS_CHANGED_BASE": old_violation})
    assert code != 0, out
    assert "old.py:1:7: F821 Undefined name `old_name`" in out, out


def test_a_planted_formatting_fault_fails_the_seam_with_ruffs_message(repo):
    (repo / "ugly.py").write_text("x   =   1\n")
    commit(repo, "plant")
    code, out = seam(repo)
    assert code != 0, out
    assert "FAIL tests/ruff.test.sh" in out, out
    assert "unformatted: File would be reformatted" in out, out
    assert "--> ugly.py:1:3" in out, out

    (repo / "ugly.py").write_text("x = 1\n")
    commit(repo, "fix")
    code, out = seam(repo)
    assert code == 0, out
    assert "PASS tests/ruff.test.sh" in out, out


def test_a_narrowed_run_checks_the_format_of_the_changed_files_only(repo):
    (repo / "old_ugly.py").write_text("x   =   1\n")
    commit(repo, "a formatting fault already on the base")
    base = rev(repo)
    (repo / "new.py").write_text("y = 2\n")
    commit(repo, "a clean change")
    code, out = seam(repo, "--changed", base)
    assert code == 0, out

    (repo / "new.py").write_text("y   =   2\n")
    commit(repo, "a formatting fault in the change")
    code, out = seam(repo, "--changed", base)
    assert code != 0, out
    assert "unformatted: File would be reformatted" in out, out
    assert "--> new.py:1:3" in out, out
    assert "old_ugly.py" not in out, out
