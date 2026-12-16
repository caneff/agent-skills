"""Tests for `drain` around a plain bundle's subagent worker (spec #2583): its run file's
clump through cleanup, the kept worktree it leaves, a restarted host, the spec-run cap wait
and the reads that must fail closed. The seam and the sandbox: `drain/drain_sandbox.py`.
"""

import json
import subprocess
from pathlib import Path

import drain_claims
import drain_errors
import drain_host
import drain_worker
import pytest
import runfile
from drain_dispatch_cap_test import await_calls
from drain_sandbox import SPEC


def run_file(sb, anchor=1):
    return json.loads(
        Path(sb.env["SPEC_RUN_CACHE_DIR"], f"drain-{anchor}.json").read_text()
    )


LOST = {"HERDR_GONE": "1", "PR_ON_PROMPT": "1"}


def cleanups(sb):
    path = Path(sb.cleanup_log)
    return path.read_text().splitlines() if path.exists() else []


def test_a_merged_plain_bundle_records_its_pr_and_cleans_up_its_locked_subagent_worktree(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "bundle ended: #1  merged" in r.stdout
    (line,) = cleanups(sb)
    assert "--unlock-agent a1 implement-1" in line, line
    (clump,) = run_file(sb)["clumps"]
    assert clump["pr_up"] == 101, "merge-cleanup refuses a subagent with no PR recorded"
    assert "merge-cleanup failed" not in r.stdout


def test_a_plain_bundle_closed_with_no_pr_closes_its_clump_before_cleanup(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    (clump,) = run_file(sb)["clumps"]
    assert clump["closed"] == "every ticket closed with no PR"
    assert "--unlock-agent a1 implement-1" in cleanups(sb)[0]


def test_a_retried_bundle_reuses_its_run_file(sb):
    sb.write_state({1: {}})
    runfile.start("drain-1", repo=sb.repo, root=sb.env["SPEC_RUN_CACHE_DIR"])
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "stopped:" not in r.stdout
    assert "bundle ended: #1  merged" in r.stdout


def test_a_restarted_host_starts_a_dead_worker_again_in_its_kept_worktree(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=LOST)
    assert r.returncode == 0, r.stdout + r.stderr
    (text,) = [
        c[3]
        for c in sb.herdr_calls()
        if c[:2] == ["agent", "prompt"] and "started again" in c[3]
    ]
    tree = str(Path(sb.repo, ".claude", "worktrees", "agent-a1"))
    assert f"Your workspace is {tree}, already on implement-1" in text
    assert "NO isolation" in text
    assert (
        f"runfile.py clump drain-1 --tickets 1 --agent <new agent id> --workspace {tree}"
        in text
    )


@pytest.mark.parametrize(
    ("env", "opening"),
    [({}, "you host this bundle's worker"), (LOST, "started again")],
    ids=["first prompt", "restarted host"],
)
def test_the_host_is_told_to_forward_a_stray_report_to_its_worker_3001(
    sb, env, opening
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    (text,) = [
        c[3]
        for c in sb.herdr_calls()
        if c[:2] == ["agent", "prompt"] and opening in c[3]
    ]
    tail = text.rsplit(">>>", 1)[1]
    assert (
        "A report for #1 from any agent other than your worker is your worker's: "
        "`SendMessage` it whole to the worker's agent id "
        "(`python3 ~/.agents/skills/implement-spec/runfile.py show drain-1` lists it)"
        in tail
    ), "said in the host's own text, scoped to this bundle and its run file"
    assert "runfile.py resume" not in tail, (
        "forwarding reads this bundle's run file, not every unsettled clump in the repo"
    )


def test_a_restarted_host_without_a_clump_still_scopes_forwarding_to_its_run_3001(
    ctx, tmp_path, monkeypatch
):
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path / "spec-run"))
    ctx.log_dir = str(tmp_path / "logs")
    text = drain_host.restart_text(ctx, 7)
    assert (
        "A report for run `drain-7` from any agent other than your worker is your worker's: "
        "`SendMessage` it whole to the worker's agent id "
        "(`python3 ~/.agents/skills/implement-spec/runfile.py show drain-7` lists it)"
        in text
    ), text


def test_a_spec_parent_waits_for_a_spec_runs_slot_before_it_is_claimed_2152(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}})
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "AWAIT_BOUND_TIMES": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [a[2:] for a in await_calls(sb)] == [["--await-slot", "--spec", "1"]] * 2
    assert "waiting: #1 no spec-run slot yet" in r.stdout
    assert "me" in sb.raw_state()["issues"]["1"].get("assignees", []), (
        "claimed as implement-dispatch claims: assigned too"
    )


def test_a_spec_claimed_while_drain_was_starting_it_stops_the_drain(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}})
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "CLAIM_ON_BRANCH": "1"})
    assert r.returncode == 1
    assert "stopped: #1 was claimed while drain was starting it" in r.stdout
    assert not Path(sb.repo, ".claude", "worktrees", "spec-1").exists()


@pytest.fixture
def plain(ctx, monkeypatch, tmp_path):
    """`ctx` on a git checkout, with run `drain-1` holding #1's subagent clump."""
    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    ctx.root = str(tmp_path)
    tree = tmp_path / ".claude" / "worktrees" / "agent-a1"
    tree.mkdir(parents=True)
    runfile.start("drain-1", root=str(cache), repo=ctx.root)
    runfile.clump("drain-1", [1], str(tree), "a1", root=str(cache))
    return ctx, cache, tree


def test_a_plain_bundles_kept_subagent_worktree_keeps_its_ticket_off_the_queue(plain):
    ctx, _, tree = plain
    assert drain_claims.kept_workspace(ctx, 1, "ticket") == str(tree)
    assert drain_claims.anchors(ctx, [(1, "t", "ticket")]) == []


def test_a_settled_clump_keeps_no_ticket(plain):
    ctx, cache, _ = plain
    runfile.close("drain-1", 1, "done", root=str(cache))
    assert drain_claims.anchors(ctx, [(1, "t", "ticket")]) == [(1, "t", "ticket")]


def test_an_unreadable_run_file_keeps_its_ticket(plain):
    ctx, cache, _ = plain
    (cache / "drain-1.json").write_text("not json")
    assert drain_claims.kept_workspace(ctx, 1, "ticket").startswith(
        "(run file unreadable"
    )
    assert drain_claims.anchors(ctx, [(1, "t", "ticket")]) == []


def test_an_unreadable_run_file_is_a_failed_look_not_a_quiet_worker(ctx, monkeypatch):
    monkeypatch.setattr(
        drain_worker, "subagent_trees", lambda ctx: ({}, set(), "drain-1.json: bad")
    )
    monkeypatch.setattr(drain_worker.drain_dispatch, "agent_status", lambda a: "idle")
    with pytest.raises(drain_errors.DrainError, match=r"drain-1\.json: bad"):
        drain_worker.host_status(ctx, "repo-host", [1])


def test_a_spec_workspace_is_unhosted_only_while_no_slice_works(ctx, monkeypatch):
    monkeypatch.setattr(drain_worker.drain_dispatch, "agent_status", lambda a: None)
    monkeypatch.setattr(drain_worker, "open_pr", lambda ctx, b: None)
    monkeypatch.setattr(drain_worker, "slices_working", lambda ctx, s: True)
    assert not drain_worker.unhosted_spec(ctx, 1, "repo-host", "spec-1")
    monkeypatch.setattr(drain_worker, "slices_working", lambda ctx, s: False)
    assert drain_worker.unhosted_spec(ctx, 1, "repo-host", "spec-1")
