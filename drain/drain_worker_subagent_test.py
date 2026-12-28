import json
import os
import subprocess
import types
from pathlib import Path

import drain_dispatch
import drain_errors
import drain_proc
import drain_worker
import pytest
from drain_testlib import SHELL, session

AGENT_ID = "a503d30c019106b32"


@pytest.fixture
def subagent_run(d, ctx, tmp_path, monkeypatch):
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
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: None)
    return types.SimpleNamespace(cache=cache, tree=str(tree), root=ctx.root)


def test_a_subagent_slice_with_a_live_job_in_its_worktree_is_working(
    d, ctx, subagent_run, monkeypatch
):
    live = {subagent_run.tree: "tests-2"}
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: live.get(ws))
    assert drain_worker.host_status(ctx, "host", [2]) == "working"
    live.clear()
    assert drain_worker.host_status(ctx, "host", [2]) is None


def test_a_subagent_slices_shell_is_found_though_its_session_sits_elsewhere(
    d, ctx, subagent_run, tmp_path
):
    # The subagent's session is the controller's own process: only the shell is in the
    # worktree.
    body = f"(cd {subagent_run.tree} && exec {SHELL.removesuffix(' &')}) &"
    with session(tmp_path, tmp_path / "controller", body):
        assert drain_proc.live_shell(subagent_run.tree) is False
        assert drain_worker.host_status(ctx, "host", [2]) == "working"
    assert drain_worker.host_status(ctx, "host", [2]) is None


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
    assert drain_worker.host_status(ctx, "host", [2]) is None, case


@pytest.mark.parametrize(
    "text",
    ['{"clumps": [], "repo": "ROOT", "run', '{"run_id": "run-2", "repo": "ROOT"}'],
    ids=["truncated", "a-run-that-fails-to-load"],
)
def test_a_run_file_that_cannot_be_read_is_a_failed_look_not_an_idle_slice(
    d, ctx, subagent_run, monkeypatch, text
):
    (subagent_run.cache / "run-2.json").write_text(
        text.replace("ROOT", subagent_run.root)
    )
    with pytest.raises(drain_errors.DrainError, match="run-2"):
        drain_worker.host_status(ctx, "host", [3])


def test_another_repos_broken_run_file_does_not_fail_this_repos_look(
    d, ctx, subagent_run
):
    (subagent_run.cache / "run-2.json").write_text(
        json.dumps({"run_id": "run-2", "repo": "/somewhere/else"})
    )
    assert drain_worker.host_status(ctx, "host", [3]) is None


def test_another_tools_torn_file_is_named_once_and_does_not_fail_the_look(
    d, ctx, subagent_run, capsys
):
    (subagent_run.cache / "run-1.candidates.json").write_text("[")
    assert drain_worker.host_status(ctx, "host", [3]) is None
    assert drain_worker.host_status(ctx, "host", [3]) is None
    said = capsys.readouterr().out
    assert said.count("unknown owner") == 1, said
    assert "run-1.candidates.json" in said, said


def test_a_worker_whose_run_file_has_no_lock_is_still_seen(
    d, ctx, subagent_run, monkeypatch
):
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: "tests-2")
    for lock in subagent_run.cache.glob("*.lock"):
        lock.unlink()
    assert drain_worker.host_status(ctx, "host", [2]) == "working"


def test_a_json_file_with_no_run_id_beside_the_run_files_is_not_read_as_a_run(
    d, ctx, subagent_run, monkeypatch
):
    (subagent_run.cache / "run-1.candidates.json").write_text("[1]")
    assert drain_worker.host_status(ctx, "host", [2]) is None
