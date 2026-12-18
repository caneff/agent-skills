"""Tests for `drain`: a lost host session started again, and a spec parent handed to it. The
seam and the sandbox: `drain/drain_sandbox.py`.
"""

from pathlib import Path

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


def test_agy_host_is_started_with_trust_settings_and_reused_and_leaves_settings_untouched(
    sb,
):
    import hashlib
    import json
    import os

    from drain_sandbox import HERE

    settings_file = Path(HERE).parent / "flow" / "agy" / "settings.json"
    before_hash = hashlib.sha256(settings_file.read_bytes()).hexdigest()
    sb.write_state({1: {}})
    r = sb.drain("--backend", "agy", "--once", env={"HERDR_UNSTARTED": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    (start,) = starts(sb)
    assert start[2:6] == ["repo-host-agy", "--kind", "agy", "--pane"]
    tail = start[start.index("--") + 1 :]
    assert tail[:4] == ["--mode", "accept-edits", "--model", "gemini-4-hydrogen-high"]
    assert tail[4] == "--settings"
    assert json.loads(tail[5]) == {"trustedWorkspaces": [os.path.realpath(sb.repo)]}
    assert " " not in tail[5], (
        'compact JSON matching --settings \'{"trustedWorkspaces":["<root>"]}\''
    )
    assert Path(sb.tmp, "logs", "host-me__repo-agy.session").read_text() == "sess-1"
    assert not Path(sb.tmp, "logs", "host-me__repo.session").exists()
    assert not sb.claude_calls()
    assert hashlib.sha256(settings_file.read_bytes()).hexdigest() == before_hash

    # Second run reuses the already-started host without starting another.
    sb.write_state({2: {}})
    r2 = sb.drain("--backend", "agy", "--once", env={"HERDR_UNSTARTED": "1"})
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert len(starts(sb)) == 1


def test_agy_host_model_is_configurable_via_env(sb):
    sb.write_state({1: {}})
    r = sb.drain(
        "--backend",
        "agy",
        "--once",
        env={"HERDR_UNSTARTED": "1", "DRAIN_AGY_HOST_MODEL": "gemini-4-neon-high"},
    )
    assert r.returncode == 0, r.stdout + r.stderr
    (start,) = starts(sb)
    tail = start[start.index("--") + 1 :]
    assert tail[tail.index("--model") + 1] == "gemini-4-neon-high"


def test_a_lost_agy_host_is_resumed_with_conversation_flag_and_falls_back_to_fresh(sb):
    sb.write_state({1: {}})
    Path(sb.tmp, "logs").mkdir()
    Path(sb.tmp, "logs", "host-me__repo-agy.session").write_text("conv-old")
    r = sb.drain(
        "--backend",
        "agy",
        "--once",
        env={"HERDR_GONE": "1", "PR_ON_PROMPT": "1", "HERDR_RESUME_FAIL": "1"},
    )
    assert r.returncode == 0, r.stdout + r.stderr
    tried = [s[s.index("--") + 1 :][:2] for s in starts(sb)]
    assert tried == [["--conversation", "conv-old"], ["--mode", "accept-edits"]] * 2
    (prompt,) = restart_prompts(sb)
    assert prompt[2] == "repo-host-agy"
    assert "send_message" in prompt[3]
    assert "--backend agy --subagent-branch" in prompt[3]


def test_agy_missing_token_or_onboarding_stops_drain_before_claiming(sb):
    from gemini_usage_fixtures import token_path

    # Missing onboarding.json
    onboarding = Path(sb.home, ".gemini", "antigravity-cli", "cache", "onboarding.json")
    onboarding.unlink()
    sb.write_state({1: {}})
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 1
    assert "stopped:" in r.stdout and "onboarding.json" in r.stdout
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]

    # Restore onboarding, remove refresh token
    onboarding.write_text('{"onboardingComplete": true}\n')
    token_path(sb.home).unlink()
    r2 = sb.drain("--backend", "agy", "--once")
    assert r2.returncode == 1
    assert "stopped: agy not logged in" in r2.stdout
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]
