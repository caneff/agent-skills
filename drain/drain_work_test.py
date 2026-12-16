"""Tests for `drain`: resume and nudge of an idle worker. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import time

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_shell
import drain_work
import drain_worker
import pytest
from drain_sandbox import SPEC
from drain_testlib import ResumeRig


def test_a_failed_check_prompts_the_worker_with_the_reason_and_waits_for_it_to_start_working(
    sb,
):
    sb.write_state({1: {}})
    sb.drain("--once", env={"DRAFT_TICKETS": "1"})
    prompts = [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert len(prompts) == 1
    assert "the PR is up but drain's check of it failed" in prompts[0][3]
    assert "still a draft" in prompts[0][3]
    assert prompts[0][4:7] == ["--wait", "--until", "working"]


def test_a_blocked_worker_with_no_pr_is_handed_over_and_never_prompted_2303(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_STATUS": "blocked"})
    assert [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]] == []
    assert "is blocked with no PR" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)


def test_a_plain_worker_idle_with_no_pr_is_resumed_once_then_handed_over_2151(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1"})
    prompts = [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert len(prompts) == 1, "the resume is the one prompt: no nudge after it"
    assert "§ Review" in prompts[0][3]
    assert "resumed: repo-1 was idle with no PR" in r.stdout
    assert "drain's one resume prompt did not help" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)


def test_a_plain_worker_that_puts_its_pr_up_after_the_resume_is_merged_2151(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"PR_ON_PROMPT": "1"})
    assert r.returncode == 0, r.stderr
    assert "resumed: repo-1 was idle with no PR" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "ready-for-human" not in sb.labels(1)


def test_a_spec_run_gets_the_spec_wall_clock_not_the_tickets(d, ctx, monkeypatch):
    monkeypatch.setattr(drain_config, "WALL_CLOCK_SECONDS", 0.1)
    monkeypatch.setattr(drain_config, "SPEC_WALL_CLOCK_SECONDS", 0.4)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "working")
    started = time.monotonic()
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert "passed the 0.4s wall clock" in str(caught.value)
    assert time.monotonic() - started >= 0.4


def test_an_idle_spec_run_with_no_pr_gets_one_resume_prompt_and_a_progress_line(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=5)
    assert (
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1) == "pr"
    )
    assert len(rig.prompts) == 1
    assert rig.prompts[0][:4] == ["herdr", "agent", "prompt", "repo-spec-1"]
    assert "idle with no integration PR" in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: repo-spec-1")], rig.said


def test_a_spec_run_idle_again_after_the_resume_is_handed_over_naming_the_resume(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert len(rig.prompts) == 1, "exactly one resume, however long it stays idle"
    assert "drain's one resume prompt did not help" in str(caught.value)
    assert rig.clock.tick >= 6, (
        "the grace restarted after the resume: two full graces, not one"
    )


def test_a_plain_worker_idle_with_no_pr_is_prompted_and_not_handed_off_yet_2151(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=5)
    assert drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert len(rig.prompts) == 1
    assert rig.prompts[0][:4] == ["herdr", "agent", "prompt", "repo-1"]
    assert "Finish /implement" in rig.prompts[0][4]
    assert "integration PR" not in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: repo-1 ")], rig.said


def test_a_plain_worker_idle_again_after_the_resume_is_a_failed_build_2151(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    with pytest.raises(drain_errors.IdleAfterResume) as caught:
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1])
    assert len(rig.prompts) == 1
    assert "drain's one resume prompt did not help" in str(caught.value)
    assert rig.clock.tick >= 6, "two full graces, not one"


def test_a_plain_worker_idle_beside_a_live_job_is_not_resumed_2151(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=8)
    monkeypatch.setattr(
        drain_worker, "live_job", lambda ws: "sweep-1" if rig.clock.tick < 6 else None
    )
    assert drain_worker.wait_for_worker(ctx, "implement-1", "repo-1", [1]) == "pr"
    assert rig.prompts == []


def spec_with_slices(d, ctx, monkeypatch, statuses, with_pr=()):
    """A `ResumeRig` whose spec #1 holds the slices of `statuses`, each in the named status."""
    rig = ResumeRig(d, ctx, monkeypatch)
    names = {
        drain_dispatch.agent_name(ctx, n, drain_config.TICKET): s
        for n, s in statuses.items()
    }
    monkeypatch.setattr(
        drain_claims, "claimed_slices", lambda ctx, spec: list(statuses)
    )
    monkeypatch.setattr(
        drain_dispatch, "agent_status", lambda name: names.get(name, "idle")
    )
    monkeypatch.setattr(
        drain_worker,
        "open_pr",
        lambda ctx, branch: (
            {"number": 9}
            if branch
            in {drain_claims.branch_of(n, drain_config.TICKET) for n in with_pr}
            else None
        ),
    )
    monkeypatch.setattr(
        drain_shell,
        "issue_view",
        lambda ctx, n, fields: {"state": "OPEN"},
    )
    return rig


def test_a_stale_spec_run_also_prompts_each_idle_slice_worker_with_no_pr_once_2350(
    d, ctx, monkeypatch
):
    statuses = {2: "idle", 3: "idle", 4: "blocked"}
    rig = spec_with_slices(d, ctx, monkeypatch, statuses, with_pr=(3,))
    with pytest.raises(drain_errors.IdleAfterResume):
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == [
        drain_dispatch.agent_name(ctx, 2, drain_config.TICKET),
        "repo-spec-1",
    ]
    assert "background command" in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: " + rig.prompts[0][3])]


def test_a_slice_prompt_that_fails_is_said_and_the_spec_is_still_resumed_2350(
    d, ctx, monkeypatch
):
    rig = spec_with_slices(d, ctx, monkeypatch, {2: "idle"})
    slice_agent = drain_dispatch.agent_name(ctx, 2, drain_config.TICKET)

    def run(cmd, cwd, timeout, preexec=None):
        rig.prompts.append(cmd)
        return (1, "no such pane") if cmd[3] == slice_agent else (0, "")

    monkeypatch.setattr(drain_shell, "run_group", run)
    with pytest.raises(drain_errors.IdleAfterResume):
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == [slice_agent, "repo-spec-1"]
    assert [t for t in rig.said if "no such pane" in t], rig.said


def test_a_slice_already_merged_into_the_spec_branch_is_not_prompted_2350(
    d, ctx, monkeypatch
):
    import tracker_memory

    rig = spec_with_slices(d, ctx, monkeypatch, {2: "idle", 3: "idle"})
    ctx.tracker = tracker_memory.MemoryTracker(merged={"spec-1": ["Closes #2"]})
    with pytest.raises(drain_errors.IdleAfterResume):
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == [
        drain_dispatch.agent_name(ctx, 3, drain_config.TICKET),
        "repo-spec-1",
    ]


def test_a_herdr_that_stops_answering_for_a_slice_still_resumes_the_spec_2350(
    d, ctx, monkeypatch
):
    rig = spec_with_slices(d, ctx, monkeypatch, {2: "idle"})
    slice_agent = drain_dispatch.agent_name(ctx, 2, drain_config.TICKET)

    def status(name):
        if name == slice_agent:
            raise drain_errors.DrainStop("herdr did not answer")
        return "idle"

    monkeypatch.setattr(drain_dispatch, "agent_status", status)
    with pytest.raises(drain_errors.IdleAfterResume):
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert [cmd[3] for cmd in rig.prompts] == ["repo-spec-1"]
    assert [t for t in rig.said if "herdr did not answer" in t], rig.said


def test_a_blocked_spec_run_is_not_resumed(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: "blocked")
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert rig.prompts == [] and "is blocked with no PR" in str(caught.value)


def test_the_wall_clock_still_bounds_a_resumed_spec_run(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch, grace=50)
    monkeypatch.setattr(drain_config, "SPEC_WALL_CLOCK_SECONDS", 60)
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(ctx, "spec-1", "repo-spec-1", [1], spec=1)
    assert len(rig.prompts) == 1 and "wall clock" in str(caught.value)


def test_work_hands_a_spec_over_after_the_resume_without_a_second_try(d, monkeypatch):
    calls = []

    def wait(ctx, branch, agent, tickets, spec=None, resumed=None):
        calls.append(spec)
        raise drain_errors.IdleAfterResume(
            "the worker repo-spec-1 is idle with no PR, and drain's one resume prompt did not help"
        )

    ctx = type(
        "Ctx",
        (),
        {
            "repo": "o/r",
            "root": "/x",
            "default": "main",
            "log_dir": "/l",
            "tracker": None,
        },
    )()
    monkeypatch.setattr(drain_worker, "wait_for_worker", wait)
    monkeypatch.setattr(drain_dispatch, "dispatch", lambda ctx, bundle, kind: None)
    monkeypatch.setattr(drain_work, "announce", lambda *a: None)
    monkeypatch.setattr(drain_work, "nudge", lambda *a: calls.append("nudge"))
    monkeypatch.setattr(
        drain_dispatch, "agent_name", lambda ctx, lead, kind: "repo-spec-1"
    )
    started = []
    results, reason = drain_work.work(ctx, 1, [], False, started, drain_config.SPEC)
    assert results is None and "resume prompt did not help" in reason
    assert calls == [1], "one wait, no nudge: the resume was the second try"


def test_a_failed_resume_prompt_is_the_one_resume_across_a_bundles_waits(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(
        drain_shell,
        "run_group",
        lambda cmd, cwd, timeout, preexec=None: (
            rig.prompts.append(cmd),
            (1, "no start"),
        )[1],
    )
    shared = set()
    for _ in range(2):  # work()'s two attempts: the second wait must not resume again
        with pytest.raises(drain_errors.DrainError):
            drain_worker.wait_for_worker(
                ctx, "spec-1", "repo-spec-1", [1], spec=1, resumed=shared
            )
    assert len(rig.prompts) == 1


def test_resume_of_a_gone_worker_is_a_worker_gone_not_a_prompt(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: None)
    with pytest.raises(drain_errors.WorkerGone):
        drain_work.resume(ctx, "repo-spec-1", spec=1)
    assert rig.prompts == []


def test_an_unresolved_ticket_is_named_before_the_first_bundle_starts(sb):
    sb.write_state(
        {
            1: {"body": "## Blocked by\n\nthe database work, probably\n"},
            2: {},
            3: {"labels": ["ready-for-agent", "in-progress"]},
        }
    )
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    pre = [x for x in lines if x.startswith("unresolved at start:")]
    reason = next(x for x in lines if x.startswith("passed over: #1 ")).split(
        "passed over: #1 ", 1
    )[1]
    assert pre == [f"unresolved at start: #1 ticket 1  {reason}"], r.stdout
    assert reason.startswith("blocker state unresolved:")
    assert lines.index(pre[0]) < next(
        i for i, x in enumerate(lines) if x.startswith("bundle started:")
    )
    assert len(sb.dispatch_runs()) == 1


def test_a_run_with_no_unresolved_ticket_prints_no_preflight_line(sb):
    sb.write_state({1: {}})
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "bundle started:" in r.stdout
    assert "unresolved at start" not in r.stdout


def test_the_preflight_is_said_before_a_resumed_bundle(sb):
    sb.write_state(
        {
            1: {"labels": ["in-progress"]},
            2: {"body": "## Blocked by\n\nthe database work, probably\n"},
            3: {},
        },
        comments=[["1", "drain anchor: implement-1"]],
    )
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "--no-track",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    r = sb.drain("--once", env={"HERDR_GONE": "1"})
    lines = r.stdout.splitlines()
    pre = next(
        i for i, x in enumerate(lines) if x.startswith("unresolved at start: #2")
    )
    assert pre < next(i for i, x in enumerate(lines) if x.startswith("bundle started:"))


def test_the_preflight_is_said_when_anchor_is_refused(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            3: {"body": "## Blocked by\n\nthe database work, probably\n"},
            9: {"labels": []},
        }
    )
    r = sb.drain("--anchor", "1")
    assert "--anchor #1 is passed over" in (r.stdout + r.stderr)
    assert "unresolved at start: #3 ticket 3" in r.stdout
