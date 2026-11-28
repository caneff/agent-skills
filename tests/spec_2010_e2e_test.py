"""Spec #2010's closing check: the seam fails on a lint violation, a format
fault, a shellcheck error, a dead doc path and a run over its time budget,
each through one full `bash tests/all.sh` in a scratch repo that holds all
four gates at once, and passes when none is planted.

Every red asserts the message of the gate meant to fire (defect class 3), and
that the other gates' suites still passed, so a red from the wrong gate
cannot satisfy a case.

Blind to: anything a human reads rather than a test asserts: whether a model
follows a skill's prose, whether a present `SKILL.md` instruction is also
unambiguous, and the harness behaviours around them (a hook denying a step, a
worker spinning on no-op tool calls, a pane closing before a question is
answered, #925)."""

import json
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
    "ruff.toml",
    "tests/all.sh",
    "tests/ruff.test.sh",
    "tests/check-ruff.py",
    "tests/shellcheck.test.sh",
    "tests/check-shellcheck.py",
    "tests/path-references.test.sh",
    "tests/check-path-references.py",
    "tests/check-section-references.py",
    "tests/check-time-budget.py",
    "all-audits/harness/auditlib.py",
    "common/shellcmd.py",
)
SUITES = (
    "tests/ruff.test.sh",
    "tests/shellcheck.test.sh",
    "tests/path-references.test.sh",
)
JOBS = "2"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def budget(repo, seconds):
    (repo / "tests" / "time-budget.json").write_text(
        json.dumps(
            {
                "measured_seconds": 1,
                "measured_date": "2026-11-28",
                "box": "fixture",
                "tests_jobs": int(JOBS),
                "budget_seconds": seconds,
            }
        )
    )


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    for rel in GATE_FILES:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, repo / rel)
    budget(repo, 100000)
    (repo / "clean.py").write_text("x = 1\n")
    (repo / "clean.sh").write_text("#!/bin/sh\necho ok\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "real.md").write_text("")
    (repo / "README.md").write_text("See `docs/real.md` and [the script](clean.sh).\n")
    git(repo, "init", "-q")
    return repo


def full_seam(repo):
    git(repo, "add", "-A")
    git(repo, *fixture_identity.c_args(), "commit", "-qm", "case")
    env = {
        **os.environ,
        "TESTS_RUN_DIR": "off",
        "TESTS_JOBS": JOBS,
        "CHECK_RUFF_PROJECT": str(ROOT),
        "CHECK_SHELLCHECK_PROJECT": str(ROOT),
    }
    env.pop("TESTS_CHANGED_BASE", None)
    r = subprocess.run(
        ["bash", "tests/all.sh"], cwd=repo, env=env, capture_output=True, text=True
    )
    return r.returncode, r.stdout + r.stderr


def assert_only_red(out, red_suite):
    # A bare run stops at its first failing suite, so a suite after it may
    # never report: what is asserted is that no other suite failed.
    for suite in SUITES:
        if suite == red_suite:
            assert f"FAIL {suite}" in out, out
        else:
            assert f"FAIL {suite}" not in out, out


def assert_all_passed(out):
    for suite in SUITES:
        assert f"PASS {suite}" in out, out


def test_a_clean_tree_passes_every_gate_within_budget(repo):
    rc, out = full_seam(repo)
    assert rc == 0, out
    assert_all_passed(out)
    assert "within budget" in out, out


def test_a_lint_violation_fails_the_seam_on_ruffs_message(repo):
    (repo / "bad.py").write_text("print(undefined_name)\n")
    rc, out = full_seam(repo)
    assert rc != 0, out
    assert "F821" in out, out
    assert_only_red(out, "tests/ruff.test.sh")


def test_a_format_fault_fails_the_seam_on_ruffs_message(repo):
    (repo / "bad.py").write_text("x = {  'a':1 }\n")
    rc, out = full_seam(repo)
    assert rc != 0, out
    assert "1 file would be reformatted" in out, out
    assert_only_red(out, "tests/ruff.test.sh")


def test_a_shellcheck_error_fails_the_seam_on_shellchecks_message(repo):
    (repo / "bad.sh").write_text('#!/bin/sh\nfor f in "$a $b"; do echo "$f"; done\n')
    rc, out = full_seam(repo)
    assert rc != 0, out
    assert "SC2066" in out, out
    assert_only_red(out, "tests/shellcheck.test.sh")


def test_a_dead_doc_path_fails_the_seam_on_the_path_checks_message(repo):
    # Rooted: its first segment is a tracked top-level directory, which is
    # what the path check reads (docs/agents/path-references.md).
    (repo / "README.md").write_text("See `docs/gone.md`.\n")
    rc, out = full_seam(repo)
    assert rc != 0, out
    assert "README.md:1: dead path `docs/gone.md`" in out, out
    assert_only_red(out, "tests/path-references.test.sh")


def test_a_run_over_its_budget_fails_the_seam_on_the_budget_message(repo):
    budget(repo, 0.001)
    rc, out = full_seam(repo)
    assert rc != 0, out
    assert "OVER BUDGET" in out, out
    assert_all_passed(out)
