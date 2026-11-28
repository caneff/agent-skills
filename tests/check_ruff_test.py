"""The lint gate (#2067), tested through its seam: `bash tests/all.sh` (and
`--changed <base>`) in a scratch repo that holds the gate's files, a
`ruff.toml` of its own and the Python under test (`gate_fixture` builds it).

Every red asserts ruff's own message or the checker's, never a bare non-zero
exit (defect class 3)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_fixture import ROOT, bare_project, commit, make_repo, path_without_uv, rev
from gate_fixture import seam as gate_seam

GATE_FILES = ("tests/ruff.test.sh", "tests/check-ruff.py")
# The fixture's own config: pyflakes only, so the gate's copied files pass
# whatever this repo's select is, and the planted F821 is the one finding.
RUFF_TOML = '[lint]\nselect = ["F"]\n'


@pytest.fixture
def repo(tmp_path):
    return make_repo(
        tmp_path, GATE_FILES, {"ruff.toml": RUFF_TOML, "clean.py": "x = 1\n"}
    )


def seam(repo, *args, env=None):
    return gate_seam(repo, "CHECK_RUFF_PROJECT", *args, env=env)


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
    bare = bare_project(tmp_path, "no-ruff")
    code, out = seam(repo, env={"CHECK_RUFF_PROJECT": str(bare)})
    assert code != 0, out
    assert "FAIL tests/ruff.test.sh" in out, out
    assert (
        f"check-ruff: ruff did not run: {bare}'s locked environment has no ruff" in out
    ), out


def test_the_seam_names_a_lockfile_out_of_step_apart_from_a_missing_ruff(
    repo, tmp_path
):
    stale = bare_project(tmp_path, "stale")
    pyproject = stale / "pyproject.toml"
    # A dependency the lockfile does not hold: `uv run --locked` refuses.
    pyproject.write_text(
        pyproject.read_text().replace("[tool.uv]", 'dependencies = ["ruff"]\n[tool.uv]')
    )
    code, out = seam(repo, env={"CHECK_RUFF_PROJECT": str(stale), "UV_OFFLINE": "1"})
    assert code != 0, out
    assert (
        f"check-ruff: ruff did not run: {stale}'s locked environment failed" in out
    ), out
    assert "has no ruff" not in out, out


def test_the_seam_fails_when_uv_is_not_on_path(repo, tmp_path):
    code, out = seam(repo, env={"PATH": path_without_uv(tmp_path)})
    assert code != 0, out
    assert "FAIL tests/ruff.test.sh" in out, out
    assert "check-ruff: uv is not on PATH, so ruff did not run" in out, out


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
    assert f"check-ruff: {path} changed: checking the whole repo" in out, out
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


def test_the_success_lines_count_the_files_ruff_read(repo):
    (repo / "fixtures").mkdir()
    (repo / "fixtures" / "bad_on_purpose.py").write_text("print(undefined_name)\n")
    (repo / "ruff.toml").write_text('extend-exclude = ["fixtures"]\n' + RUFF_TOML)
    (repo / "two.py").write_text("y = 2\n")
    commit(repo, "an excluded fixture and a second file")
    # The seam hides a passing suite's output, so the checker runs alone.
    r = subprocess.run(
        [sys.executable, "tests/check-ruff.py"],
        cwd=repo,
        env={**os.environ, "CHECK_RUFF_PROJECT": str(ROOT)},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    # tests/check-ruff.py, tests/pinned_gate.py, auditlib.py, shellcmd.py,
    # clean.py and two.py: six read, the excluded fixture not counted.
    assert "check-ruff: check: 6 files read: All checks passed!" in r.stdout, r.stdout
    assert "check-ruff: format: 6 files read: 6 files already formatted" in r.stdout
