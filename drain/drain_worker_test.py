"""Tests for `drain`: the wait on a worker. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import subprocess

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_host
import drain_shell
import drain_work
import drain_worker
import pytest
from drain_sandbox import read
from drain_testlib import ResumeRig, mem_issue, wait_outcome


def test_a_worker_still_working_is_waited_for_until_it_goes_idle(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_WORKING_POLLS": "4"})
    assert r.returncode == 0, r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    gets = [c for c in sb.herdr_calls() if c[:2] == ["agent", "get"]]
    assert len(gets) >= 5


def test_an_idle_worker_with_no_pr_is_a_failed_build_not_a_wait_forever(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert "is idle with no PR" in sb.handed_comment(1)[0]


def test_a_worker_that_is_gone_with_no_pr_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_GONE": "1"})
    assert "the worker repo-host is gone" in sb.handed_comment(1)[0]
    assert [c for c in sb.prompts() if "started again" not in c[3]] == [], (
        "nothing to prompt past the one restart"
    )


def test_a_herdr_that_cannot_be_asked_stops_the_drain(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_DOWN": "1"})
    assert r.returncode == 1
    assert "stopped: herdr agent get repo-host:" in r.stdout
    assert "ready-for-human" not in sb.labels(1)


def test_a_herdr_that_hangs_stops_the_drain_naming_herdr(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_HANG": "1", "DRAIN_HERDR_SECONDS": "0.5"})
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "stopped: herdr agent get repo-host: timed out after 0.5s" in r.stdout
    assert "ready-for-human" not in sb.labels(1)


def test_a_light_tier_worker_that_landed_on_main_with_no_pr_is_a_merge(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1"})
    assert r.returncode == 0, r.stderr
    assert "#1  (landed on main, no PR)" in r.stdout
    assert "implement-1" in read(sb.cleanup_log)


def test_a_rerun_with_a_gone_worker_and_no_pr_hands_the_ticket_over(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == [], (
        "a resumed ticket is waited on, never dispatched twice"
    )
    assert "ready-for-human" in sb.labels(1)


def test_a_blocked_worker_is_a_failed_build_not_a_wait_for_the_wall_clock(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_STATUS": "blocked"})
    assert "is blocked with no PR" in sb.handed_comment(1)[0]


def test_a_transient_look_failure_does_not_fail_the_build(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_FLAKY": "2"})
    assert r.returncode == 0, r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_dispatch_that_fails_after_the_claim_is_this_bundles_failed_build(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once", env={"DISPATCH_FAIL_AFTER_CLAIM": "1", "HERDR_GONE": "1"})
    assert "stopped" not in r.stdout
    assert len(sb.dispatch_runs()) == 1, (
        "a failure after the claim is not retried by dispatching again"
    )
    assert "ready-for-human" in sb.labels(1)
    assert sb.handed_comment(1)[0].count("Last failure") == 1


def test_a_worker_that_never_goes_idle_fails_at_the_wall_clock(d, ctx, monkeypatch):
    monkeypatch.setattr(drain_config, "WALL_CLOCK_SECONDS", 0.3)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "working")
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-host", [1])
    assert "passed the 0.3s wall clock" in str(caught.value)


def test_a_plain_worker_idle_beside_live_work_in_its_worktree_is_working_not_a_failed_build(
    d, ctx, monkeypatch, tmp_path
):
    """The host session sits idle while its subagent works: the run file's clump, with live
    work in its worktree, is what says the bundle is working (spec #2583)."""
    import runfile

    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    tree = tmp_path / "agent-a1"
    tree.mkdir()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    ctx.root = str(tmp_path)
    runfile.start("drain-1", root=str(cache), repo=ctx.root)
    runfile.clump("drain-1", [1], str(tree), "a1", root=str(cache))
    monkeypatch.setattr(
        drain_worker,
        "live_job",
        lambda ws: "tests-1" if ws == str(tree) and rig.clock.tick < 6 else None,
    )
    assert wait_outcome(ctx, "implement-1", "repo-host", [1]) == "pr"
    assert rig.prompts == [], "work in the worktree restarted the idle grace"


def test_a_plain_worker_idle_with_no_live_work_is_nudged_once_then_a_failed_build(
    d, ctx, monkeypatch, tmp_path
):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(tmp_path / "none"))
    with pytest.raises(drain_errors.IdleAfterResume, match="did not help"):
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-host", [1])
    assert len(rig.prompts) == 1
    assert "SendMessage" in rig.prompts[0][4]


def test_a_spec_run_idle_while_its_slice_workers_work_is_not_a_failed_build(
    d, ctx, monkeypatch
):
    # A stepped clock: one tick per poll, so no real time decides the outcome. Slices work for
    # ticks 0-5, the grace (3) starts at tick 6 and would end at 9, the PR appears at tick 8.
    # With no slice-work reset the grace would have ended at tick 3.
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        drain_worker, "slices_working", lambda ctx, spec: rig.clock.tick < 6
    )
    assert wait_outcome(ctx, "spec-1", "repo-spec-1", [1], spec=1) == "pr"
    assert rig.prompts == []


@pytest.mark.parametrize(
    "statuses, expected",
    [
        ({"repo-2": "idle", "repo-3": "working"}, True),
        ({"repo-2": "idle", "repo-3": "blocked"}, False),
        ({"repo-2": "done", "repo-3": None}, False),
    ],
)
def test_a_slice_worker_counts_as_working_only_while_it_is_working(
    d, ctx, monkeypatch, statuses, expected
):
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(drain_dispatch, "agent_status", statuses.get)
    assert drain_worker.slices_working(ctx, 1) is expected, statuses


def test_a_slice_idle_beside_its_own_live_job_counts_as_working_2227(
    d, ctx, monkeypatch
):
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2, 3])
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "idle")
    live = {drain_claims.workspace_path(ctx, 3, drain_config.TICKET): "ci-rerun-3"}
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: live.get(ws))
    assert drain_worker.slices_working(ctx, 1) is True
    live.clear()
    assert drain_worker.slices_working(ctx, 1) is False


def test_a_blocked_slice_is_not_held_by_a_live_job_2227(d, ctx, monkeypatch):
    monkeypatch.setattr(drain_claims, "claimed_slices", lambda ctx, spec: [2])
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "blocked")
    monkeypatch.setattr(drain_worker, "live_job", lambda ws: "j")
    assert drain_worker.slices_working(ctx, 1) is False


def test_stop_worker_says_whether_the_pane_is_closed_2303(d, monkeypatch):
    import shellcmd

    closed = []
    monkeypatch.setattr(shellcmd, "herdr", lambda args, **kw: closed.append(args))
    monkeypatch.setattr(drain_dispatch, "agent_info", lambda name: {"pane_id": "p1"})
    assert drain_dispatch.stop_worker("w") is True and closed == [
        ["pane", "close", "p1"]
    ]
    monkeypatch.setattr(drain_dispatch, "agent_info", lambda name: None)
    assert drain_dispatch.stop_worker("w") is True, (
        "a worker already gone has no pane left"
    )

    def cannot_ask(name):
        raise drain_errors.DrainStop("herdr is down")

    monkeypatch.setattr(drain_dispatch, "agent_info", cannot_ask)
    assert drain_dispatch.stop_worker("w") is False, (
        "a herdr that cannot be asked closed nothing"
    )
    monkeypatch.setattr(drain_dispatch, "agent_info", lambda name: {"pane_id": "p1"})

    def refuse(args, **kw):
        raise shellcmd.CmdError("herdr pane close p1: refused")

    monkeypatch.setattr(shellcmd, "herdr", refuse)
    assert drain_dispatch.stop_worker("w") is False


@pytest.mark.parametrize(
    "closed, said", [(True, "pane is closed"), (False, "may still be running")]
)
def test_a_handoff_comment_says_the_pane_is_closed_only_when_it_is_2303(
    d, ctx, monkeypatch, closed, said
):
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(
        [
            mem_issue(5, ["in-progress"], assignees=[{"login": "me"}]),
            mem_issue(6, ["in-progress"], assignees=[{"login": "me"}]),
        ]
    )
    monkeypatch.setattr(drain_dispatch, "stop_worker", lambda name: closed)
    monkeypatch.setattr(drain_claims, "bundle_of", lambda ctx, anchor, kind: [5, 6])
    drain_work.hand_to_chris(ctx, 5, "boom.", drain_config.SPEC)
    comment = ctx.tracker.issue(5)["comments"][-1]["body"]
    assert said in comment
    assert ("pane is closed" in comment) is closed


def test_a_plain_bundles_handoff_names_no_pane_it_did_not_close(d, ctx, monkeypatch):
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(
        [mem_issue(5, ["in-progress"], assignees=[{"login": "me"}])]
    )
    stopped = []
    monkeypatch.setattr(drain_dispatch, "stop_worker", stopped.append)
    monkeypatch.setattr(drain_claims, "bundle_of", lambda ctx, anchor, kind: [5])
    drain_work.hand_to_chris(ctx, 5, "boom.", drain_config.TICKET)
    comment = ctx.tracker.issue(5)["comments"][-1]["body"]
    assert "subagent of the repo's host session" in comment
    assert "pane is closed" not in comment
    assert stopped == []


def test_an_unreadable_jobs_directory_is_not_no_job_2303(d, tmp_path, monkeypatch):
    blocked = tmp_path / "jobs-is-a-file"
    blocked.write_text("")
    monkeypatch.setattr(drain_config, "JOBS_DIR", str(blocked))
    with pytest.raises(drain_errors.DrainError, match="jobs"):
        drain_worker.live_job(str(tmp_path))
    monkeypatch.setattr(drain_config, "JOBS_DIR", str(tmp_path / "missing"))
    assert drain_worker.live_job(str(tmp_path)) is None


def test_a_resume_prompt_that_fails_is_handed_over_not_nudged_2303(d, ctx, monkeypatch):
    ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(
        drain_shell,
        "run_group",
        lambda cmd, cwd, timeout, preexec=None: (1, "timed out"),
    )
    with pytest.raises(drain_errors.IdleAfterResume, match="resume prompt failed"):
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1])


def test_a_blocked_worker_with_no_pr_past_the_grace_is_handed_over_without_a_nudge_2303(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "blocked")
    with pytest.raises(drain_errors.IdleAfterResume, match="blocked"):
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert rig.prompts == []


def test_a_host_gone_again_after_its_restart_is_a_failed_build_not_a_second_restart(
    d, ctx, monkeypatch
):
    ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(drain_worker, "host_status", lambda ctx, agent, bundle: None)
    restarted = []
    monkeypatch.setattr(
        drain_host, "restart", lambda ctx, anchor, spec: restarted.append(anchor)
    )
    with pytest.raises(drain_errors.WorkerGone):
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-host", [1])
    assert restarted == [1]
