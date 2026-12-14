"""`implement/seam_deploy.py`, moved out of `selector_check_test.py` with the module."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity
import seam_deploy
import seam_gate
from selector_check_test import SCRIPT, SEAM_HEAD


# --- `deploy_of` (#1726): the optional post-merge deploy line drain reads ---
def test_a_deploy_line_is_read_with_its_declared_and_default_owed_markers():
    text = (
        SEAM_HEAD
        + "- **Deploy**: `node deploy.mjs --since {before}`\n- **Owed marker**: `Still owed, by eye:`\n"
    )
    deploy, why = seam_deploy.deploy_in(text)
    assert why is None
    assert deploy.command == "node deploy.mjs --since {before}"
    assert deploy.markers == ("Still owed, by eye:", "owed:")


def test_no_deploy_line_is_no_deploy_and_no_reason():
    assert seam_deploy.deploy_in(SEAM_HEAD) == (None, None)


def test_a_deploy_line_in_a_fence_is_an_example_not_a_declaration():
    text = SEAM_HEAD + "\n```\n- **Deploy**: `make deploy`\n```\n"
    assert seam_deploy.deploy_in(text) == (None, None)


@pytest.mark.parametrize(
    "text, why",
    [
        ("# Notes\n\nno section\n", "no `## End-to-end seam` section"),
        (SEAM_HEAD + "- **Deploy**: **\n", "`Deploy` line names no command"),
    ],
)
def test_a_deploy_that_cannot_be_read_names_why_and_is_never_no_deploy(text, why):
    deploy, found = seam_deploy.deploy_in(text)
    assert deploy is None and why in found


def test_an_unreadable_agents_file_is_a_reason(tmp_path):
    deploy, why = seam_deploy.deploy_of(str(tmp_path))
    assert deploy is None and "no AGENTS.md could be read" in why


def test_deploy_and_owed_marker_lines_are_not_gate_text():
    plain = seam_gate.gate_text(seam_gate.seam_section(SEAM_HEAD))
    with_deploy = (
        SEAM_HEAD
        + "- **Deploy**: `node deploy.mjs --run {before}`\n- **Owed marker**: `owed run:`\n"
    )
    assert seam_gate.gate_text(seam_gate.seam_section(with_deploy)) == plain


def test_owed_markers_are_the_leading_backticked_spans_not_words_quoted_in_the_prose_after_them():
    text = (
        SEAM_HEAD
        + "- **Owed marker**: `A:`, `B:` — lines `deploy.mjs` prints, carried by `drain`\n"
    )
    deploy, _ = seam_deploy.deploy_in(text + "- **Deploy**: `make deploy`\n")
    assert deploy.markers == ("A:", "B:", "owed:")


# --- `deploy` (#2296): /implement's merge runs the repo's Deploy line ---


def deploy_repo(tmp_path, section, branch="main"):
    """A checkout holding `section` as its AGENTS.md, on `branch`, with
    `origin/HEAD` naming main; returns it and its head sha."""
    root = tmp_path / "deploy-repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(section)

    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        **fixture_identity.env(),
    }

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(root), *args],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("add", "AGENTS.md")
    git("commit", "-q", "-m", "x")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    if branch != "main":
        git("checkout", "-q", "-b", branch)
    return root, git("rev-parse", "HEAD")


def deploy_run(root, before, env=None):
    return subprocess.run(
        [sys.executable, SCRIPT, "deploy", "--root", str(root), "--before", before],
        capture_output=True,
        text=True,
        env=env,
    )


OWED = "- **Owed marker**: `Still owed, by eye:`\n"


def test_deploy_runs_the_declared_command_with_before_filled_and_carries_owed_lines(
    tmp_path,
):
    root, sha = deploy_repo(
        tmp_path,
        SEAM_HEAD
        + "- **Deploy**: `sh -c 'echo since {before}; echo Still owed, by eye: the toolbar; echo noise'`\n"
        + OWED,
    )
    done = deploy_run(root, sha)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"since {sha}" in done.stdout
    assert "deploy: Still owed, by eye: the toolbar" in done.stdout.splitlines()
    assert "deploy: noise" not in done.stdout


def test_a_repo_with_no_deploy_line_says_none_is_declared(tmp_path):
    root, sha = deploy_repo(tmp_path, SEAM_HEAD)
    done = deploy_run(root, sha)
    assert done.returncode == 0
    assert done.stdout.strip() == "no deploy declared"


def test_a_failing_deploy_is_reported_failed_with_its_exit_status(tmp_path):
    root, sha = deploy_repo(tmp_path, SEAM_HEAD + "- **Deploy**: `sh -c 'exit 3'`\n")
    done = deploy_run(root, sha)
    assert done.returncode == 1
    assert "deploy failed: exited 3" in done.stdout


def test_an_unreadable_deploy_declaration_is_a_refusal_not_no_deploy(tmp_path):
    root, sha = deploy_repo(tmp_path, "# Notes\n\nno section\n")
    done = deploy_run(root, sha)
    assert done.returncode == 2
    assert "no `## End-to-end seam` section" in done.stderr
    assert "no deploy declared" not in done.stdout


@pytest.mark.parametrize("before", ["", "<before>", "0" * 40])
def test_a_before_that_is_no_commit_is_refused_and_nothing_runs(tmp_path, before):
    ran = tmp_path / "ran"
    root, _ = deploy_repo(tmp_path, SEAM_HEAD + f"- **Deploy**: `touch {ran}`\n")
    done = deploy_run(root, before)
    assert done.returncode == 1
    assert "is not a commit here" in done.stdout
    assert not ran.exists()


def test_a_checkout_off_the_default_branch_is_refused_and_nothing_runs(tmp_path):
    ran = tmp_path / "ran"
    root, sha = deploy_repo(
        tmp_path, SEAM_HEAD + f"- **Deploy**: `touch {ran}`\n", branch="spec-9"
    )
    done = deploy_run(root, sha)
    assert done.returncode == 1
    assert "the checkout is on spec-9, not main" in done.stdout
    assert not ran.exists()


def test_a_timed_out_deploy_has_its_whole_process_group_killed(tmp_path):
    pidfile = tmp_path / "child.pid"
    root, sha = deploy_repo(
        tmp_path,
        SEAM_HEAD + f"- **Deploy**: `sh -c 'sleep 30 & echo $! > {pidfile}; wait'`\n",
    )
    done = deploy_run(root, sha, env={**os.environ, "DRAIN_DEPLOY_SECONDS": "1"})
    assert done.returncode == 1
    assert "timed out after 1 s (its process group was killed)" in done.stdout
    child = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and Path(f"/proc/{child}").exists():
        stat = Path(f"/proc/{child}/stat").read_text().split(") ", 1)[-1]
        if stat.startswith("Z"):
            break
        time.sleep(0.05)
    alive = Path(f"/proc/{child}").exists() and not Path(
        f"/proc/{child}/stat"
    ).read_text().split(") ", 1)[-1].startswith("Z")
    assert not alive, f"the deploy's child {child} outlived the timeout"
