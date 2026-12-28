import subprocess
from pathlib import Path

import drain_claims
import drain_config
import drain_shell
import drain_worker
import pytest

import drain


def add_worktree(sb, n=1):
    """A kept workspace and branch `implement-<n>`, as a hand-over leaves them."""
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        f"implement-{n}",
        sb.worktree(n),
        "origin/main",
    )


HANDED = [
    ["1", "drain anchor: implement-1"],
    ["1", "drain could not land this ticket (x)"],
]


def test_a_ticket_handed_over_and_readied_again_gets_a_fresh_build_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    add_worktree(sb)
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "moved aside: #1 workspace and branch implement-1 -> attempt-1-1" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert "attempt-1-1" in sb.git(sb.repo, "branch", "--list")
    assert Path(sb.repo, ".claude", "worktrees", "attempt-1-1").is_dir()


def test_a_branch_left_behind_with_no_workspace_is_moved_aside_too_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    sb.git(sb.repo, "branch", "implement-1", "origin/main")
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "moved aside: #1 branch implement-1 -> attempt-1-1" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]
    assert "attempt-1-1" in sb.git(sb.repo, "branch", "--list")


def test_a_kept_workspace_with_no_hand_over_note_is_left_alone_2317(sb):
    sb.write_state({1: {}})
    add_worktree(sb)
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert sb.dispatch_runs() == []
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


def test_a_second_hand_over_moves_aside_to_the_next_free_attempt_name_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    sb.git(sb.repo, "branch", "attempt-1-1", "origin/main")
    add_worktree(sb)
    r = sb.drain("--once")
    assert "implement-1 -> attempt-1-2" in r.stdout


def test_a_specs_open_finish_pr_is_still_kept_and_said_2632(sb):
    sb.write_state(
        {1: {"labels": ["ready-for-agent", "spec"]}},
        comments=HANDED,
        prs={
            "spec-1": {
                "number": 101,
                "url": "https://example.test/pull/101",
                "head": "x",
                "closes": [1],
                "draft": False,
                "status": "CLEAN",
            }
        },
    )
    sb.git(sb.repo, "branch", "spec-1", "origin/main")
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert "kept: #1 spec-1 has an open PR" in r.stdout
    assert "spec-1" in sb.git(sb.repo, "branch", "--list")


@pytest.mark.parametrize("label", ["in-progress", "ready-for-human"])
def test_a_claimed_or_human_held_ticket_is_never_moved_aside_2317(sb, label):
    sb.write_state({1: {"labels": ["ready-for-agent", label]}}, comments=HANDED)
    add_worktree(sb)
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


def test_a_move_that_fails_puts_the_branch_back_and_says_so_2317(sb):
    sb.write_state({1: {}}, comments=HANDED)
    add_worktree(sb)
    sb.git(sb.repo, "worktree", "lock", sb.worktree(1))
    r = sb.drain("--once")
    assert "not moved aside: #1 implement-1" in r.stdout
    assert "\nmoved aside:" not in r.stdout
    branches = sb.git(sb.repo, "branch", "--list")
    assert "implement-1" in branches and "attempt-1-1" not in branches
    assert sb.dispatch_runs() == []


def _seed_mixed_clump(sb, anchor, owner):
    import runfile

    cache = sb.env["SPEC_RUN_CACHE_DIR"]
    runfile.start(f"drain-me__repo-{anchor}", repo=sb.repo, root=cache)
    if owner == "agy":
        sb_branch = f"subagent-Worker-{anchor}-self-a{anchor}"
        ws = Path(
            sb.home, ".gemini", "antigravity-cli", "worktrees", "host-conv", sb_branch
        )
        ws.mkdir(parents=True, exist_ok=True)
        runfile.clump(
            f"drain-me__repo-{anchor}",
            [anchor],
            str(ws),
            f"conv-a{anchor}",
            backend="agy",
            subagent_branch=sb_branch,
            root=cache,
        )
    else:
        ws = Path(sb.repo, ".claude", "worktrees", f"agent-a{anchor}")
        ws.mkdir(parents=True, exist_ok=True)
        runfile.clump(
            f"drain-me__repo-{anchor}", [anchor], str(ws), f"a{anchor}", root=cache
        )


def push_open_pr(sb, anchor):
    wt = sb.worktree(anchor)
    sb.git(
        sb.repo, "worktree", "add", "-q", "-b", f"implement-{anchor}", wt, "origin/main"
    )
    Path(wt, f"w-{anchor}.txt").write_text("built\n")
    sb.git(wt, "add", ".")
    sb.git(wt, "commit", "-qm", f"build {anchor}")
    sb.git(wt, "push", "-q", "origin", f"HEAD:implement-{anchor}")
    st = sb.state()
    st["prs"][f"implement-{anchor}"] = {
        "number": 100 + anchor,
        "url": f"https://example.test/pull/{100 + anchor}",
        "closes": [anchor],
        "head": sb.git(wt, "rev-parse", "HEAD"),
        "draft": False,
        "status": "CLEAN",
        "body": f"Closes #{anchor}\n\nDoor: two-way: nothing\n",
    }
    sb.save(st)


@pytest.mark.parametrize(
    ("owner", "runner"),
    [("claude", "agy"), ("agy", "claude")],
    ids=["claude-to-agy", "agy-to-claude"],
)
def test_mixed_backend_inflight_with_no_pr_passes_over_naming_owner_3018(
    sb, owner, runner
):
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    _seed_mixed_clump(sb, 1, owner)
    r = sb.drain("--backend", runner, "--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        f"passed over: #1 in-progress under --backend {owner} with no open PR"
        in r.stdout
    )
    assert "in-progress" in sb.labels(1)
    assert sb.handed_comment(1) == []
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert [m[0] for m in sb.state()["merged"]] == [[2]]
    assert not sb.prompts()


@pytest.mark.parametrize(
    ("owner", "runner"),
    [("claude", "agy"), ("agy", "claude")],
    ids=["claude-to-agy", "agy-to-claude"],
)
def test_mixed_backend_inflight_with_open_pr_merges_and_cleans_up_3018(
    sb, owner, runner
):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    _seed_mixed_clump(sb, 1, owner)
    push_open_pr(sb, 1)
    r = sb.drain("--backend", runner, "--once", env={"HERDR_STATUS": "working"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sb.dispatch_runs() == []
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert "bundle ended: #1  merged" in r.stdout
    cleanup = Path(sb.cleanup_log).read_text()
    if owner == "claude":
        assert "--unlock-agent a1 implement-1" in cleanup
    else:
        assert "--unlock-agent" not in cleanup and "implement-1" in cleanup


def test_mixed_backend_open_pr_failure_hands_over_without_cross_backend_nudge_3018(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    _seed_mixed_clump(sb, 1, "claude")
    push_open_pr(sb, 1)
    sb.set_seam("false")
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "handed to Chris" in r.stdout
    assert sb.prompts() == [], (
        "no cross-backend nudge sent to agy host for claude worker"
    )
    assert sb.hands() == []


def test_other_backend_clump_ignores_foreign_repo_and_settled_clumps_3018(
    d, ctx, tmp_path, monkeypatch
):
    import runfile

    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    other = tmp_path / "other-repo"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    ctx.root = str(tmp_path / "this-repo")
    subprocess.run(["git", "init", "-q", ctx.root], check=True)

    runfile.start("drain-o__r-1", root=str(cache), repo=str(other))
    runfile.clump(
        "drain-o__r-1",
        [1],
        str(tmp_path / "ws1"),
        "conv-1",
        backend="agy",
        subagent_branch="subagent-Worker-1-self-a1",
        root=str(cache),
    )
    assert drain_claims.other_backend_clump(ctx, "implement-1") is None

    runfile.start("drain-o__r-2", root=str(cache), repo=ctx.root)
    runfile.clump(
        "drain-o__r-2",
        [2],
        str(tmp_path / "ws2"),
        "conv-2",
        backend="agy",
        subagent_branch="subagent-Worker-2-self-a2",
        root=str(cache),
    )
    assert drain_claims.other_backend_clump(ctx, "implement-2")[0] == "agy"
    runfile.close("drain-o__r-2", 2, "done", root=str(cache))
    assert drain_claims.other_backend_clump(ctx, "implement-2") is None


def test_unreadable_run_file_fails_closed_for_mixed_backend_guard_3018(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    cache = Path(sb.env["SPEC_RUN_CACHE_DIR"])
    cache.mkdir(parents=True, exist_ok=True)
    (cache / "drain-me__repo-1.json").write_text("not json")
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed over: #1 run file unreadable" in r.stdout
    assert "in-progress" in sb.labels(1)
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    # The file is a run file of this repo whether or not a `.lock` sits beside it, so the
    # host's look at it fails and the host is told which file.
    assert [p[3] for p in sb.prompts() if "drain-me__repo-1.json" in p[3]], sb.prompts()


def test_mixed_backend_open_pr_that_disappears_mid_wait_passes_over_without_handing_to_chris_3018(
    d, sb, monkeypatch
):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    _seed_mixed_clump(sb, 1, "claude")
    push_open_pr(sb, 1)
    calls = {"n": 0}
    real_open_pr = drain_shell.open_pr

    def disappearing_pr(ctx, branch):
        calls["n"] += 1
        return real_open_pr(ctx, branch) if calls["n"] == 1 else None

    monkeypatch.setattr(drain_shell, "open_pr", disappearing_pr)
    monkeypatch.setattr(
        drain_claims,
        "claimed_issues",
        lambda ctx: [{"number": 1, "labels": [{"name": "in-progress"}]}],
    )
    # Run via in-process drain() so monkeypatched open_pr covers resumable -> wait_for_worker.
    import tracker

    monkeypatch.setenv("FAKE_STATE", sb.state_path)
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", sb.env["SPEC_RUN_CACHE_DIR"])
    monkeypatch.setenv("PATH", sb.drain_env()["PATH"])
    ctx = drain_config.Ctx(
        sb.repo,
        "me/repo",
        "origin/main",
        str(Path(sb.tmp, "logs")),
        8,
        None,
        tracker.GhTracker("me/repo"),
        drain_config.AGY,
    )
    Path(ctx.log_dir).mkdir(parents=True, exist_ok=True)
    res = drain.drain(ctx, 1, "--once")
    assert res.handed == []
    assert "in-progress" in sb.labels(1)
    assert sb.handed_comment(1) == []


def test_mixed_backend_open_pr_waits_for_live_work_in_owner_workspace_3018(
    d, ctx, tmp_path, monkeypatch
):
    import runfile

    cache = tmp_path / "spec-run"
    monkeypatch.setenv("SPEC_RUN_CACHE_DIR", str(cache))
    ctx.root = str(tmp_path / "repo")
    subprocess.run(["git", "init", "-q", ctx.root], check=True)
    ws = tmp_path / "repo" / ".claude" / "worktrees" / "agent-a1"
    ws.mkdir(parents=True)
    runfile.start("drain-o__r-1", root=str(cache), repo=ctx.root)
    runfile.clump("drain-o__r-1", [1], str(ws), "a1", root=str(cache))
    ctx.backend = drain_config.AGY

    ticks = {"n": 0}
    monkeypatch.setattr(
        drain_worker,
        "live_work",
        lambda path, subagent=False: (
            ticks.__setitem__("n", ticks["n"] + 1) or ticks["n"] < 3
        ),
    )
    monkeypatch.setattr(drain_shell, "open_pr", lambda c, b: {"number": 101})
    monkeypatch.setattr(drain_shell, "say_where", lambda *a, **k: None)
    assert (
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-host-agy", [1]) == "pr"
    )
    assert ticks["n"] == 3
