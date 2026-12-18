"""Tests for `drain`: a lost host session started again, and a spec parent handed to it. The
seam and the sandbox: `drain/drain_sandbox.py`.
"""

import os
import subprocess
from pathlib import Path

import drain_dispatch
import pytest
import shellcmd

LOST = {"HERDR_GONE": "1", "PR_ON_PROMPT": "1"}


def starts(sb):
    return [c for c in sb.herdr_calls() if c[:2] == ["agent", "start"]]


def session_file(sb):
    return Path(sb.tmp, "logs", "host-me__repo.session")


def restart_prompts(sb):
    return [
        c
        for c in sb.herdr_calls()
        if c[:2] == ["agent", "prompt"] and "started again" in c[3]
    ]


def test_a_lost_host_is_started_again_and_handed_the_run_file_and_the_bundle_continues(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env=LOST)
    assert r.returncode == 0, r.stdout + r.stderr
    (prompt,) = restart_prompts(sb)
    assert prompt[2] == "repo-host"
    assert "runfile.py resume --repo " + sb.repo in prompt[3]
    assert "`drain-1`" in prompt[3]
    assert (
        "/implement 1 --tier heavy --controller subagent --run drain-1" in prompt[3]
    ), "a worker that died with the old session is started again from its first prompt"
    assert "agent-a1, already on implement-1" in prompt[3], "in its kept worktree"
    assert len(starts(sb)) == 2, "the host was started, lost, and started again"
    assert (
        "restarted: the host session repo-host was gone with #1 unfinished" in r.stdout
    )
    assert "bundle ended: #1  merged" in r.stdout
    assert sb.handed_comment(1) == []


def test_a_lost_host_whose_session_was_recorded_is_resumed_not_replaced(sb):
    sb.write_state({1: {}})
    Path(sb.tmp, "logs").mkdir()
    session_file(sb).write_text("sess-old")
    r = sb.drain("--once", env=LOST)
    assert r.returncode == 0, r.stdout + r.stderr
    for start in starts(sb):
        assert start[start.index("--") + 1 :][:2] == ["--resume", "sess-old"], start


def test_a_session_that_cannot_be_resumed_gets_a_fresh_one_in_the_same_pane(sb):
    sb.write_state({1: {}})
    Path(sb.tmp, "logs").mkdir()
    session_file(sb).write_text("sess-old")
    r = sb.drain("--once", env={**LOST, "HERDR_RESUME_FAIL": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    tried = [s[s.index("--") + 1 :][:1] for s in starts(sb)]
    assert tried == [["--resume"], ["--model"]] * 2, tried
    assert "bundle ended: #1  merged" in r.stdout


def test_a_host_that_is_still_there_is_prompted_and_never_started_again(sb):
    sb.write_state({1: {}})
    r = sb.drain(
        "--once",
        env={
            "FAIL_TICKETS": "1",
            "PR_ON_PROMPT": "1",
            "DRAIN_IDLE_GRACE_SECONDS": "0.2",
        },
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert starts(sb) == []
    assert [c for c in sb.herdr_calls() if c[:2] == ["tab", "create"]] == []
    assert "resumed: repo-host was idle with no PR" in r.stdout


def test_a_host_lost_a_second_time_is_a_failed_build(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"HERDR_GONE": "1", "FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(restart_prompts(sb)) == 1, "one restart per host, however often it goes"
    comment = sb.handed_comment(1)[0]
    assert "the worker repo-host is gone and the build has no PR" in comment
    assert "restarted its host session" in comment


def test_the_host_session_id_is_recorded_for_the_next_restart(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"HERDR_SESSION": "sess-9"})
    assert session_file(sb).read_text() == "sess-9"


def test_a_spec_whose_integration_branch_read_failed_is_passed_over_and_claims_nothing(
    sb,
):
    sb.spec_state()
    r = sb.drain(env={"BRANCH_READ_FAIL": "1", "SPEC_SLICES": "2"})
    assert "passed over: #1" in r.stdout, r.stdout
    assert "ready-for-agent" in sb.labels(1) and "in-progress" not in sb.labels(1)
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]


def test_a_spec_workspace_under_the_repo_is_ignored_by_git(sb):
    sb.spec_state()
    sb.drain("--once", env={"SPEC_SLICES": "2"})
    assert "/.claude/worktrees/" in Path(sb.repo, ".git", "info", "exclude").read_text()
    assert sb.git(sb.repo, "status", "--porcelain") == ""


@pytest.mark.parametrize(
    "call",
    [
        lambda ctx: shellcmd.herdr(["--help"]),
        lambda ctx: shellcmd.herdr_agent("x-host"),
        lambda ctx: drain_dispatch.prompt(ctx, "x-host", "hi"),
        lambda ctx: drain_dispatch.ensure_host(ctx),
        lambda ctx: drain_dispatch.stop_worker("x-host"),
    ],
    ids=[
        "shellcmd.herdr",
        "shellcmd.herdr_agent",
        "prompt",
        "ensure_host",
        "stop_worker",
    ],
)
def test_unmocked_herdr_calls_fail_loudly_2973(ctx, call):
    with pytest.raises(pytest.fail.Exception, match="herdr"):
        call(ctx)


def test_herdr_on_path_is_guarded_against_reaching_the_real_binary_2973(
    tmp_path, monkeypatch
):
    spy_log = tmp_path / "spy.log"
    spy_dir = tmp_path / "outer-bin"
    spy_dir.mkdir()
    spy = spy_dir / "herdr"
    spy.write_text(
        f"#!/usr/bin/env python3\nopen({str(spy_log)!r}, 'a').write('called\\n')\n"
    )
    spy.chmod(0o755)
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + str(spy_dir))
    r = subprocess.run(["herdr", "--help"], capture_output=True, text=True)
    assert r.returncode != 0
    assert "must not reach the real herdr" in r.stderr
    assert not spy_log.exists()
