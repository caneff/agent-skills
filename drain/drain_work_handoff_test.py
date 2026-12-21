"""Tests for `drain`: waiting specs and tickets handed over then readied again. The seam
and the sandbox: `drain/drain_sandbox.py`.
"""

import subprocess
import types
from pathlib import Path

import drain_claims
import drain_config
import drain_finish
import drain_queue
import drain_shell
import drain_worker
import frontier
import pytest
from drain_sandbox import SPEC
from drain_testlib import mem_issue

import drain

BLOCKED_BY_4 = "## Blocked by\n\n- #4\n"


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


def spec_waiting_state(sb, slice3=None):
    """Spec #1 whose slice #2 its run builds and closes, and whose slice #3 stays blocked by #4."""
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: slice3 or {"parent": 1, "body": BLOCKED_BY_4},
            4: {"labels": []},
        }
    )


WAIT_ENV = {
    "SPEC_SLICES": "2",
    "FAIL_TICKETS": "1",
    "CLOSE_AT": "0",
    "CLOSE_ISSUES": "2",
}


def test_a_spec_run_idle_with_no_pr_whose_open_slices_are_all_blocked_is_waiting_not_handed_over_2317(
    sb,
):
    spec_waiting_state(sb)
    r = sb.drain("--once", env=WAIT_ENV)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "handed to Chris" not in r.stdout
    assert "stopped:" not in r.stdout
    assert "nothing to drain" not in r.stdout
    assert "bundle ended: #1  waiting on #4" in r.stdout
    assert "spec runs waiting on blockers:\n  #1  waiting on #4" in r.stdout
    assert "in-progress" in sb.labels(1) and "ready-for-human" not in sb.labels(1)
    assert sb.handed_comment(1) == []
    assert Path(sb.repo, ".claude", "worktrees", "spec-1").is_dir()
    assert not sb.prompts(), "a spec run waiting on a blocker is not prompted to finish"


def test_a_spec_run_with_a_ready_slice_left_is_still_a_failed_build_2317(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: {"parent": 1},
            4: {"parent": 1, "body": "## Blocked by\n\n- #5\n"},
            5: {"labels": []},
        }
    )
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "FAIL_TICKETS": "1"})
    assert "waiting on" not in r.stdout
    assert "handed to Chris" in r.stdout


def test_a_spec_run_with_an_unresolved_slice_is_not_waiting_2317(sb):
    ambiguous = BLOCKED_BY_4 + "\n" + BLOCKED_BY_4
    spec_waiting_state(sb, {"parent": 1, "body": ambiguous})
    r = sb.drain("--once", env=WAIT_ENV)
    assert "waiting on" not in r.stdout
    assert "handed to Chris" in r.stdout


@pytest.mark.parametrize(
    "buckets, human, expect",
    [
        (
            {"slice": [{"spec": 1}], "blocked": [], "upstream": [], "unresolved": []},
            [],
            [],
        ),
        (
            {
                "slice": [],
                "blocked": [{"number": 3, "blockers": [4]}],
                "upstream": [],
                "unresolved": [],
            },
            [3],
            [],
        ),
        (
            {
                "slice": [],
                "blocked": [{"number": 3, "blockers": []}],
                "upstream": [],
                "unresolved": [],
            },
            [],
            [],
        ),
        (
            {
                "slice": [],
                "blocked": [
                    {"number": 3, "blockers": [4]},
                    {"number": 5, "blockers": []},
                ],
                "upstream": [],
                "unresolved": [],
            },
            [],
            [],
        ),
        (
            {"slice": [], "blocked": [], "upstream": [], "unresolved": [{"number": 3}]},
            [],
            [],
        ),
        (
            {
                "slice": [],
                "blocked": [
                    {"number": 3, "blockers": [4]},
                    {"number": 5, "blockers": [6, 4]},
                ],
                "upstream": [],
                "unresolved": [],
            },
            [],
            [4, 6],
        ),
        (
            {
                "slice": [],
                "blocked": [],
                "upstream": [{"number": 3, "blockers": [8]}],
                "unresolved": [],
            },
            [],
            [8],
        ),
    ],
)
def test_a_spec_is_waiting_only_when_every_open_slice_names_a_blocker_2317(
    d, monkeypatch, buckets, human, expect
):

    issues = [mem_issue(n, ["ready-for-agent"]) for n in (3, 5)]
    ctx = types.SimpleNamespace(
        repo="o/r", tracker=types.SimpleNamespace(issues=lambda label: issues)
    )
    monkeypatch.setattr(frontier, "frontier", lambda *a, **k: buckets)
    monkeypatch.setattr(drain_claims, "parent_number", lambda ctx, issue: 1)
    monkeypatch.setattr(drain_queue, "native_blockers", lambda ctx, issue: ())
    monkeypatch.setattr(
        drain_queue, "human_held_specs", lambda ctx, specs: {1: "x"} if human else {}
    )
    assert drain_worker.spec_waiting_on(ctx, 1) == expect


def test_a_foreign_native_blocker_is_no_ticket_to_wait_on_and_does_not_break_the_sort(
    d, monkeypatch
):
    issues = [mem_issue(n, ["ready-for-agent"]) for n in (3, 5)]
    ctx = types.SimpleNamespace(
        repo="o/r", tracker=types.SimpleNamespace(issues=lambda label: issues)
    )
    buckets = {
        "slice": [],
        "blocked": [
            {"number": 3, "blockers": [], "why": "native dependencies"},
            {"number": 5, "blockers": [7], "why": ""},
        ],
        "upstream": [],
        "unresolved": [],
    }
    monkeypatch.setattr(frontier, "frontier", lambda *a, **k: buckets)
    monkeypatch.setattr(drain_claims, "parent_number", lambda ctx, issue: 1)
    monkeypatch.setattr(
        drain_queue, "native_blockers", lambda ctx, issue: ["o/other#9", 2]
    )
    monkeypatch.setattr(drain_queue, "human_held_specs", lambda ctx, specs: {})
    assert drain_worker.spec_waiting_on(ctx, 1) == [2, 7]


def test_waiting_specs_count_as_bundles_and_no_failure_2317(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    ctx = type("Ctx", (), {"log_dir": "/logs"})()
    prog = drain.Progress(None)
    prog.failures = 1
    prog.deferred[9] = {"outcome": drain_finish.DEFERRED}
    for spec in (1, 5, 9):
        waiting = {"outcome": drain_finish.WAITING, "tickets": [spec], "blockers": [4]}
        assert (
            drain.record_bundle(ctx, prog, spec, drain_config.SPEC, [waiting], None)
            is None
        )
    assert (prog.failures, prog.done, prog.handed) == (0, 3, [])
    assert len(prog.waiting) == 3
    assert 9 not in prog.deferred, (
        "a waiting outcome releases deferred PRs like any other"
    )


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


def test_a_handed_over_ticket_with_an_open_pr_is_kept_and_said_2317(sb):
    sb.write_state(
        {1: {}},
        comments=HANDED,
        prs={
            "implement-1": {
                "number": 101,
                "url": "https://example.test/pull/101",
                "head": "x",
                "closes": [1],
                "draft": False,
                "status": "CLEAN",
            }
        },
    )
    add_worktree(sb)
    r = sb.drain("--once")
    assert "moved aside" not in r.stdout
    assert "kept: #1 implement-1 has an open PR" in r.stdout
    assert sb.dispatch_runs() == []
    assert "implement-1" in sb.git(sb.repo, "branch", "--list")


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


def _push_open_pr(sb, anchor):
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
    _push_open_pr(sb, 1)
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
    _push_open_pr(sb, 1)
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
    assert not sb.prompts()


def test_mixed_backend_open_pr_that_disappears_mid_wait_passes_over_without_handing_to_chris_3018(
    d, sb, monkeypatch
):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    _seed_mixed_clump(sb, 1, "claude")
    _push_open_pr(sb, 1)
    calls = {"n": 0}
    real_open_pr = drain_worker.open_pr

    def disappearing_pr(ctx, branch):
        calls["n"] += 1
        return real_open_pr(ctx, branch) if calls["n"] == 1 else None

    monkeypatch.setattr(drain_worker, "open_pr", disappearing_pr)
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
    monkeypatch.setattr(drain_worker, "open_pr", lambda c, b: {"number": 101})
    monkeypatch.setattr(drain_shell, "say_where", lambda *a, **k: None)
    assert (
        drain_worker.wait_for_worker(ctx, "implement-1", "repo-host-agy", [1]) == "pr"
    )
    assert ticks["n"] == 3
