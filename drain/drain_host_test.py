"""Tests for `drain`: a lost host session started again, and a spec parent handed to it. The
seam and the sandbox: `drain/drain_sandbox.py`.
"""

import json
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
    assert "`drain-me__repo-1`" in prompt[3]
    assert (
        "/implement 1 --tier heavy --controller subagent --run drain-me__repo-1"
        in prompt[3]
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
    assert "--backend agy --subagent-branch subagent-Worker-1-self-a1" in prompt[3]


def test_agy_restart_text_refuses_missing_subagent_branch_without_fabricating(
    ctx, tmp_path, monkeypatch
):
    import json
    import subprocess

    import drain_config
    import drain_host
    import runfile

    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    ctx.root = str(tmp_path)
    ctx.backend = drain_config.AGY
    ctx.log_dir = str(tmp_path / "logs")
    Path(ctx.log_dir).mkdir()
    Path(ctx.log_dir, "o__r-drain-o__r-1.prompt").write_text("/implement 1")
    runfile.start("drain-o__r-1", root=str(cache), repo=ctx.root)
    raw = json.loads((cache / "drain-o__r-1.json").read_text())
    raw["clumps"] = [
        {
            "tickets": [1],
            "workspace": "/tmp/ws",
            "agent": "conv-1",
            "kind": "subagent",
            "landed": None,
        }
    ]
    (cache / "drain-o__r-1.json").write_text(json.dumps(raw))
    text = drain_host.restart_text(ctx, 1)
    assert "subagent-restarted" not in text
    assert "runfile.py clump" not in text
    assert "its clump has no subagent_branch" in text


def test_agy_missing_token_onboarding_or_path_stops_before_chooser_and_claiming(
    sb, monkeypatch
):
    import os
    import shutil

    from gemini_usage_fixtures import token_path

    onboarding = Path(sb.home, ".gemini", "antigravity-cli", "cache", "onboarding.json")
    onboarding.unlink()
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 1
    assert "stopped:" in r.stdout and "onboarding.json" in r.stdout
    assert sb.agy_calls() == []
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]
    assert not any("drain chooser:" in b for _, b in sb.state()["comments"])
    assert any("drain anchor withdrawn:" in b for _, b in sb.state()["comments"])

    onboarding.write_text('{"onboardingComplete": true}\n')
    token_path(sb.home).unlink()
    r2 = sb.drain("--backend", "agy", "--once")
    assert r2.returncode == 1
    assert "stopped: agy not logged in" in r2.stdout
    assert sb.agy_calls() == []
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]

    from gemini_usage_fixtures import write_agy_token

    write_agy_token(sb.home)
    Path(sb.bin, "agy").unlink()
    no_agy_path = os.pathsep.join(
        p
        for p in os.environ["PATH"].split(os.pathsep)
        if not (Path(p) / "agy").exists()
    )
    assert shutil.which("agy", path=sb.bin + os.pathsep + no_agy_path) is None
    r3 = sb.drain(
        "--backend", "agy", "--once", env={"PATH": sb.bin + os.pathsep + no_agy_path}
    )
    assert r3.returncode == 1
    assert "stopped: agy is not on PATH" in r3.stdout
    assert sb.agy_calls() == []
    assert sb.dispatch_runs() == []
    assert not any("drain chooser:" in b for _, b in sb.state()["comments"])


def test_agy_host_model_blank_env_falls_back_to_default(sb):
    for blank in ("", "   "):
        sb.write_state({1: {}})
        r = sb.drain(
            "--backend",
            "agy",
            "--once",
            env={"HERDR_UNSTARTED": "1", "DRAIN_AGY_HOST_MODEL": blank},
        )
        assert r.returncode == 0, r.stdout + r.stderr
        start = starts(sb)[-1]
        tail = start[start.index("--") + 1 :]
        assert tail[tail.index("--model") + 1] == "gemini-4-hydrogen-high"


def mcp_config(start):
    """The `mcpServers` dict in the file `--mcp-config` names in one `agent start`, else
    `None`. The argv never carries the servers themselves: their keys stay off it."""
    tail = start[start.index("--") + 1 :]
    if "--mcp-config" not in tail:
        return None
    assert "--strict-mcp-config" in tail, tail
    path = Path(tail[tail.index("--mcp-config") + 1])
    assert path.stat().st_mode & 0o077 == 0, "the config file is private"
    return json.loads(path.read_text())["mcpServers"]


def test_a_host_starts_with_the_user_servers_minus_the_ones_no_drain_path_calls(sb):
    servers = {
        n: {"command": n, "headers": {"x-api-key": "sekrit"}}
        for n in (
            "exa",
            "c4ai",
            "windows-mcp",
            "nvidia-broadcast",
            "google-docs",
            "new-one",
        )
    }
    Path(sb.home, ".claude.json").write_text(json.dumps({"mcpServers": servers}))
    sb.write_state({1: {}})
    r = sb.drain("--once", env=LOST)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "sekrit" not in json.dumps(starts(sb)), "a server's key reached the argv"
    configs = [mcp_config(s) for s in starts(sb)]
    assert configs and all(set(c) == {"exa", "c4ai", "new-one"} for c in configs), (
        configs
    )


def test_a_host_whose_claude_json_is_unreadable_starts_with_every_server_and_says_so(
    sb,
):
    Path(sb.home, ".claude.json").write_text("{nope")
    sb.write_state({1: {}})
    r = sb.drain("--once", env=LOST)
    assert r.returncode == 0, r.stdout + r.stderr
    assert starts(sb) and all(mcp_config(s) is None for s in starts(sb))
    assert "cannot read MCP servers" in r.stderr


def test_a_claude_json_that_is_not_an_object_starts_the_host_with_every_server(sb):
    Path(sb.home, ".claude.json").write_text("[1]")
    sb.write_state({1: {}})
    r = sb.drain("--once", env=LOST)
    assert r.returncode == 0, r.stdout + r.stderr
    assert starts(sb) and all(mcp_config(s) is None for s in starts(sb))
    assert "cannot read MCP servers" in r.stderr
