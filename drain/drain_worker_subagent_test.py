"""Tests for `drain`: liveness of subagent slices. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import json
import os
import subprocess
import types
from pathlib import Path

import drain_claims
import drain_dispatch
import drain_errors
import drain_proc
import drain_worker
import pytest
from drain_testlib import SHELL, session

AGENT_ID = "a503d30c019106b32"


@pytest.fixture
def subagent_run(d, ctx, tmp_path, monkeypatch):
    """A spec run whose slice #2 is a subagent: a real run file naming this checkout, and
    the agent's isolation worktree. herdr knows no pane for any slice."""
    import runfile

    root = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    ctx.root = os.path.realpath(root)
    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    tree = Path(ctx.root, ".claude", "worktrees", f"agent-{AGENT_ID}")
    tree.mkdir(parents=True)
    runfile.start("run-1", root=str(cache), repo=ctx.root)
    runfile.clump("run-1", [2], str(tree), AGENT_ID, root=str(cache))
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2])
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: None)
    return types.SimpleNamespace(cache=cache, tree=str(tree), root=ctx.root)


def test_a_subagent_slice_with_a_live_job_in_its_worktree_is_working(
    d, ctx, subagent_run, monkeypatch
):
    live = {subagent_run.tree: "tests-2"}
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: live.get(ws))
    assert drain_worker.slices_working(ctx, 1) is True
    live.clear()
    assert drain_worker.slices_working(ctx, 1) is False


def test_a_subagent_slices_shell_is_found_though_its_session_sits_elsewhere(
    d, ctx, subagent_run, tmp_path
):
    # The subagent's session is the controller's own process: only the shell is in the
    # worktree.
    body = f"(cd {subagent_run.tree} && exec {SHELL.removesuffix(' &')}) &"
    with session(tmp_path, tmp_path / "controller", body):
        assert drain_proc.live_shell(subagent_run.tree) is False
        assert drain_worker.slices_working(ctx, 1) is True
    assert drain_worker.slices_working(ctx, 1) is False


@pytest.mark.parametrize("case", ["landed", "another-repo"])
def test_a_subagent_clump_that_is_not_this_runs_live_work_is_not_working(
    d, ctx, subagent_run, tmp_path, monkeypatch, case
):
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: "tests-2")
    if case == "landed":
        record = json.loads((subagent_run.cache / "run-1.json").read_text())
        record["clumps"][0]["landed"] = "a" * 40
        (subagent_run.cache / "run-1.json").write_text(json.dumps(record))
    else:
        ctx.root = str(tmp_path / "other")
    assert drain_worker.slices_working(ctx, 1) is False, case


@pytest.mark.parametrize("text", ["{", '{"repo": "ROOT"}'])
def test_a_run_file_that_cannot_be_read_is_a_failed_look_not_an_idle_slice(
    d, ctx, subagent_run, monkeypatch, text
):
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [3])
    (subagent_run.cache / "run-2.json").write_text(
        text.replace("ROOT", subagent_run.root)
    )
    (subagent_run.cache / "run-2.json.lock").write_text("")
    with pytest.raises(drain_errors.DrainError, match="run-2"):
        drain_worker.slices_working(ctx, 1)


def test_a_landed_subagent_slice_beside_an_unread_run_file_is_not_working(
    d, ctx, subagent_run
):
    """A landed slice stays claimed until the integration PR and has no pane: another
    run file failing to parse is no reason to fail the look at it."""
    import fixture_identity
    import runfile

    subprocess.run(
        ["git", "-C", subagent_run.root, "commit", "-q", "--allow-empty", "-m", "x"],
        check=True,
        env={**os.environ, **fixture_identity.env()},
    )
    sha = subprocess.run(
        ["git", "-C", subagent_run.root, "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    runfile.land("run-1", 2, sha, root=str(subagent_run.cache))
    (subagent_run.cache / "run-2.json").write_text("{")
    (subagent_run.cache / "run-2.json.lock").write_text("")
    assert drain_worker.slices_working(ctx, 1) is False


def test_a_candidates_file_beside_the_run_files_is_not_read_as_a_run(
    d, ctx, subagent_run, monkeypatch
):
    # Slice #3 has no pane and no worktree, so an unread run file would raise for it.
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2, 3])
    (subagent_run.cache / "run-1.candidates.json").write_text("[")
    assert drain_worker.slices_working(ctx, 1) is False
