import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_shell
import drain_tries
import drain_work
import drain_worker
import pytest
from drain_sandbox import SPEC
from drain_testlib import ResumeRig, handed


def test_a_blocked_worker_with_no_pr_is_handed_over_and_never_prompted_2303(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1", "HERDR_STATUS": "blocked"})
    assert sb.prompts() == []
    assert "is blocked with no PR" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)


def test_a_plain_worker_idle_with_no_pr_is_resumed_once_then_handed_over_2151(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_TICKETS": "1"})
    prompts = sb.prompts()
    assert len(prompts) == 1, "the resume is the one prompt: no nudge after it"
    assert "§ Review" in prompts[0][3]
    assert "resumed: repo-host was idle with no PR" in r.stdout
    assert "drain's one resume prompt did not help" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)


def test_a_plain_worker_that_puts_its_pr_up_after_the_resume_is_merged_2151(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"PR_ON_PROMPT": "1"})
    assert r.returncode == 0, r.stderr
    assert "resumed: repo-host was idle with no PR" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "ready-for-human" not in sb.labels(1)


def test_an_idle_finish_worker_with_no_pr_gets_one_resume_prompt_and_a_progress_line(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=5)
    assert (
        drain_worker.wait_for_worker(
            ctx, "spec-1", "repo-host", [1], kind=drain_config.SPEC
        )
        == "pr"
    )
    assert len(rig.prompts) == 1
    assert rig.prompts[0][:4] == ["herdr", "agent", "prompt", "repo-host"]
    assert "idle with no integration PR" in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: repo-host")], rig.said


def test_a_plain_worker_idle_with_no_pr_is_prompted_and_not_handed_off_yet_2151(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=5)
    assert drain_worker.wait_for_worker(ctx, "implement-1", "repo-host", [1]) == "pr"
    assert len(rig.prompts) == 1
    assert rig.prompts[0][:4] == ["herdr", "agent", "prompt", "repo-host"]
    assert "Finish /implement" in rig.prompts[0][4]
    assert "integration PR" not in rig.prompts[0][4]
    assert [t for t in rig.said if t.startswith("resumed: repo-host ")], rig.said


def test_a_host_gone_in_a_conflicts_fix_round_ends_the_wait_3072(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch, pr_at=0)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: None)
    monkeypatch.setattr(drain_shell, "pr_head", lambda ctx, branch: "a" * 40)
    try:
        ended = drain_worker.wait_for_worker(
            ctx,
            "implement-1",
            "repo-host",
            [1],
            wait=drain_worker.Wait(unmoved="a" * 40),
        )
    except drain_errors.DrainError as exc:
        ended = str(exc)
    assert ended == "pr" and rig.clock.tick < 3


def test_a_push_ends_the_wait_on_an_unmoved_head_and_not_the_grace_3143(
    d, ctx, monkeypatch
):
    ctx = drain_config.Ctx(
        ctx.root, ctx.repo, "origin/main", "/logs", 1, None, ctx.tracker
    )
    rig = ResumeRig(d, ctx, monkeypatch, grace=50, pr_at=0)
    monkeypatch.setattr(
        drain_shell,
        "pr_head",
        lambda ctx, branch: ("a" if rig.clock.tick < 5 else "b") * 40,
    )
    ended = drain_worker.wait_for_worker(
        ctx,
        "implement-1",
        "repo-host",
        [1],
        wait=drain_worker.Wait(unmoved="a" * 40),
    )
    assert (ended, rig.clock.tick) == ("pr", 5)


def test_a_plain_worker_idle_again_after_the_resume_is_a_failed_build_2151(
    d, ctx, monkeypatch
):
    rig = ResumeRig(d, ctx, monkeypatch)
    with pytest.raises(drain_errors.IdleAfterResume) as caught:
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-host", [1])
    assert len(rig.prompts) == 1
    assert "SendMessage" in rig.prompts[0][4]
    assert "drain's one resume prompt did not help" in str(caught.value)
    assert rig.clock.tick >= 6, "two full graces, not one"


def test_the_wall_clock_still_bounds_a_resumed_worker(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch, grace=50)
    monkeypatch.setattr(drain_config, "WALL_CLOCK_SECONDS", 60)
    with pytest.raises(drain_errors.DrainError) as caught:
        drain_worker.wait_for_worker(
            ctx, "spec-1", "repo-host", [1], kind=drain_config.SPEC
        )
    assert len(rig.prompts) == 1 and "wall clock" in str(caught.value)


def test_work_hands_a_finish_over_after_the_resume_without_a_second_try(d, monkeypatch):
    calls = []

    def wait(ctx, branch, agent, tickets, kind, **_):
        calls.append(kind)
        raise drain_errors.IdleAfterResume(
            "the worker repo-host is idle with no PR, and drain's one resume prompt did not help"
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
    monkeypatch.setattr(drain_work, "_start_bundle", lambda *a: None)
    monkeypatch.setattr(drain_work, "announce", lambda *a: None)
    monkeypatch.setattr(drain_claims, "noted", lambda *a: set())
    monkeypatch.setattr(drain_work, "nudge", lambda *a: calls.append("nudge"))
    started = []
    results, reason = drain_work.work(
        ctx, 1, [], False, started, drain_config.SPEC, set()
    )
    assert results is None and "resume prompt did not help" in str(reason)
    assert calls == [drain_config.SPEC], (
        "one wait, no nudge: the resume was the second try"
    )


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
    shared = drain_worker.Wait()
    for _ in range(2):  # work()'s two attempts: the second wait must not resume again
        with pytest.raises(drain_errors.DrainError):
            drain_worker.wait_for_worker(
                ctx, "spec-1", "repo-host", [1], kind=drain_config.SPEC, wait=shared
            )
    assert len(rig.prompts) == 1


def test_resume_of_a_gone_worker_is_a_worker_gone_not_a_prompt(d, ctx, monkeypatch):
    rig = ResumeRig(d, ctx, monkeypatch)
    monkeypatch.setattr(drain_dispatch, "agent_status", lambda name: None)
    with pytest.raises(drain_errors.WorkerGone):
        drain_worker.resume(ctx, "repo-host", drain_config.SPEC)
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


def tried_lines(comment):
    return [x for x in comment.splitlines() if x.startswith("- try ")]


def test_the_comment_lists_each_try_what_it_committed_and_how_it_ended(sb):
    sb.write_state({1: {}})
    sb.set_seam("false")
    sb.drain("--once")
    first, second = tried_lines(handed(sb))
    assert first.startswith("- try 1 (started the worker): 1 commit (`"), first
    assert "build 1`); ended: seam `false` failed" in first, first
    assert second.startswith("- try 2 (prompted with try 1's failure): no new commit; ")
    assert "ended: seam `false` failed" in second, second


def test_the_comment_says_the_idle_worker_was_resumed(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    (only,) = tried_lines(handed(sb))
    assert "drain also prompted it to continue while idle with no PR" in only, only
    assert "resume prompt did not help" in only, only


def test_the_comment_says_the_failed_checks_were_rerun(sb):
    sb.write_state({1: {}})
    sb.drain(
        "--once",
        env={
            "STATUS": "UNSTABLE",
            "CHECK_CONCLUSION": "FAILURE",
            "RERUN_FAILS": "1",
            "DRAIN_RERUN_WAIT": "0.3",
            "PR_SETTLE_POLL": "0",
        },
    )
    first, second = tried_lines(handed(sb))
    assert "drain also re-ran its failed checks" in first, first
    assert "re-ran" not in second, second


def test_commits_that_cannot_be_read_are_said_not_counted_as_none(sb):
    ctx = type("Ctx", (), {"root": sb.repo, "default": "origin/main"})()
    assert drain_tries.commits(ctx, "no-such-branch", "0" * 40).startswith(
        "commits unread: "
    )


def test_mains_commits_a_worker_merged_in_are_not_listed_as_its_own(sb):
    ctx = type("Ctx", (), {"root": sb.repo, "default": "origin/main"})()
    sb.git(sb.repo, "checkout", "-q", "-b", "implement-1", "origin/main")
    since = drain_tries.head(ctx, "implement-1")
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "mine")
    sb.git(sb.repo, "checkout", "-q", "main")
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "theirs")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.git(sb.repo, "checkout", "-q", "implement-1")
    sb.git(sb.repo, "merge", "-q", "--no-ff", "-m", "merge main", "origin/main")
    said = drain_tries.commits(ctx, "implement-1", since)
    assert "mine" in said and "merge main" in said and "theirs" not in said, said


def test_a_door_hold_becomes_a_door_failure_and_a_plain_hold_does_not_3308():
    door = drain_work.failure_of(drain_errors.DoorHold("one-way door: money spent"))
    assert (door.door, str(door)) == (True, "one-way door: money spent")
    assert not drain_work.failure_of(drain_errors.Hold("a hold")).door


def test_a_red_seam_failure_carries_what_main_had_red_3308():
    red = drain_errors.SeamRed("seam red", ["a"], ["b"], True)
    failure = drain_work.failure_of(red)
    assert (failure.on_main, failure.only_pr, failure.main_failed) == (
        ("a",),
        ("b",),
        True,
    )
    assert not failure.door


def test_a_wait_that_ends_in_a_pr_clears_the_unmoved_head(monkeypatch):
    """A conflict's head ends the next wait on a push; once a wait returns, the
    try after a plain failure must not inherit it."""
    seen = []

    def wait(ctx, branch, agent, tickets, kind, wait, **_):
        seen.append(wait.unmoved)
        if len(seen) == 1:
            raise drain_errors.Conflict("dirty", "h" * 40)
        return "pr"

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

    def verify(*a):
        raise drain_errors.DrainError("seam red")

    monkeypatch.setattr(drain_worker, "wait_for_worker", wait)
    monkeypatch.setattr(drain_work, "verify_and_merge", verify)
    monkeypatch.setattr(drain_work, "_start_bundle", lambda *a: None)
    monkeypatch.setattr(drain_work, "announce", lambda *a: None)
    monkeypatch.setattr(drain_work, "nudge", lambda *a: None)
    monkeypatch.setattr(drain_claims, "noted", lambda *a: set())
    monkeypatch.setattr(drain_tries, "head", lambda *a: "s")
    monkeypatch.setattr(drain_tries, "commits", lambda *a: [])
    drain_work.work(ctx, 1, [], False, [], drain_config.TICKET, set())
    assert seen[:3] == [None, "h" * 40, None], seen


def test_a_worker_idle_with_only_a_draft_pr_has_not_put_a_pr_up_3329(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"DRAFT_TICKETS": "1"})
    prompts = sb.prompts()
    assert len(prompts) == 1
    assert "it is not done" in prompts[0][3]
    assert "the PR is up but" not in prompts[0][3]
    assert "SendMessage" in prompts[0][3], "a plain bundle's nudge goes to the host"
    assert prompts[0][4:7] == ["--wait", "--until", "working"]


def test_a_nudge_on_a_ready_pr_carries_the_reason_the_check_failed_3329():
    text = drain_work.nudge_text("it is DIRTY", True, "ticket")
    assert "the PR is up but drain's check of it failed: it is DIRTY" in text
    assert "the PR is not up yet" in drain_work.nudge_text("idle", False, "ticket")
