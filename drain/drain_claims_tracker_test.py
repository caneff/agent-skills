"""Tests for `drain`: claims and merges on the in-memory tracker. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from pathlib import Path

import drain_claims
import drain_config
import drain_dispatch
import drain_errors
import drain_finish
import drain_queue
import drain_shell
import drain_work
import pytest
from drain_sandbox import STATUS_TAIL, read, write
from drain_testlib import mem_issue

import drain


def test_resumable_and_claimed_slices_each_read_the_claimed_queue_once(
    d, ctx, monkeypatch
):
    """`resumable` and `claimed_slices` share `claimed_issues`, one tracker read per call. They
    run at different moments of a pass (the pick, then every look at a spec run whose slices are
    claimed after dispatch), so each must read live: one read shared across them would be stale."""
    import tracker_memory

    mem = tracker_memory.MemoryTracker(
        [
            mem_issue(1, ["spec", "in-progress"]),
            mem_issue(2, ["in-progress"], parent=1),
            mem_issue(3, ["in-progress", "ready-for-human"], parent=1),
            mem_issue(4, ["in-progress"], pull_request={"url": "u"}),
        ]
    )
    reads = []
    monkeypatch.setattr(
        mem, "claimed", lambda real=mem.claimed: reads.append(1) or real()
    )
    ctx.tracker = mem
    assert drain_claims.claimed_slices(ctx, 1) == [2]
    assert len(reads) == 1
    drain_claims.resumable(ctx, set())
    assert len(reads) == 2
    assert [i["number"] for i in drain_claims.claimed_issues(ctx)] == [1, 2]


def test_read_queue_runs_on_the_in_memory_tracker_and_lists_it_once(d, ctx):
    import tracker_memory

    mem = tracker_memory.MemoryTracker(
        [
            mem_issue(5, ["ready-for-agent"], body="## Blocked by\n\nNone\n"),
            mem_issue(
                6,
                ["ready-for-agent", "ready-for-human"],
                body="## Blocked by\n\nNone\n",
            ),
            mem_issue(7, ["ready-for-agent", "in-progress"]),
        ]
    )
    listed = []
    real = mem.issues
    ctx.tracker = type(
        "Spy",
        (),
        {
            "__getattr__": lambda self, name: getattr(mem, name),
            "issues": lambda self, label: listed.append(label) or real(label),
        },
    )()
    queue, waiting, stranded, passed, _ = drain_queue.read_queue(ctx)
    assert (
        queue == [(5, "t5", drain_config.TICKET)] and waiting == [] and stranded == []
    )
    assert dict(passed)[6] == "ready-for-human" and dict(passed)[7].startswith(
        "claimed"
    )
    assert listed == ["ready-for-agent"], (
        "the frontier classifies drain's own listing, not a second read"
    )
    assert "issues" not in vars(mem), "the tracker itself is never patched"


def test_a_tracker_that_cannot_answer_is_a_drain_error(d, ctx):
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(broken={"claimed": "gh down"})
    with pytest.raises(drain_errors.DrainError, match="gh down"):
        drain_claims.claimed_issues(ctx)


def test_once_drains_a_ticket_through_the_in_memory_tracker_with_no_gh(
    sb, d, monkeypatch
):
    """#1785's named seam: `drain --once` (the loop `main` runs, given its `Ctx`) on the in-memory
    tracker. Git, herdr, merge-cleanup and the seam are the sandbox's real repo and stubs; every
    tracker question goes to `MemoryTracker`, and a `gh` that is run at all fails the test."""
    import tracker_memory

    for key, value in sb.drain_env().items():
        monkeypatch.setenv(key, value)
    gh_log = str(Path(sb.tmp, "gh-called.log"))
    write(Path(sb.bin, "gh"), f'#!/bin/sh\necho "$@" >> {gh_log}\nexit 1\n', 0o755)
    monkeypatch.setattr(drain_config, "IDLE_GRACE_SECONDS", 0.3)
    branch = "implement-1"
    view = {
        "number": 101,
        "url": "https://example.test/pull/101",
        "isDraft": False,
        "state": "OPEN",
        "mergeStateStatus": "CLEAN",
        "statusCheckRollup": [],
        "closingIssuesReferences": [{"number": 1}],
        "body": "Door: two-way: nothing",
        "baseRefName": "main",
        "headRefName": branch,
    }
    mem = tracker_memory.MemoryTracker(
        [mem_issue(1, ["ready-for-agent"], body="## Blocked by\n\nNone\n")],
        prs=[{"number": 101, "url": view["url"], "head": branch}],
        pr_views={branch: view, 101: view},
        repo="me/repo",
    )

    def dispatch(
        ctx, bundle, kind
    ):  # implement-dispatch and its worker: claim, build, push, PR
        assert (bundle, kind) == ([1], drain_config.TICKET)
        mem.issue(1)["labels"] = [{"name": "in-progress"}]
        wt = drain_claims.workspace_path(ctx, 1, kind)
        sb.git(sb.repo, "worktree", "add", "-q", "-b", branch, wt, "origin/main")
        write(Path(wt, "work-1.txt"), "built\n")
        sb.git(wt, "add", ".")
        sb.git(wt, "commit", "-qm", "build 1")
        sb.git(wt, "push", "-q", "origin", f"HEAD:{branch}")
        head = sb.git(wt, "rev-parse", "HEAD")
        view.update(headRefOid=head, mergeCommit={"oid": "m" + head})

    monkeypatch.setattr(drain_dispatch, "dispatch", dispatch)

    ctx = drain_config.Ctx(
        sb.repo,
        "me/repo",
        "origin/main",
        str(Path(sb.tmp, "logs")),
        drain_config.BUNDLE_MAX,
        None,
        mem,
    )
    Path(ctx.log_dir).mkdir(parents=True)
    result = drain.drain(ctx, 1, "--once")

    assert result.stop is None and result.ended == "--once reached", result
    assert [(m["tickets"], m["via"], m["sha"]) for m in result.merged] == [
        ([1], view["url"], "m" + view["headRefOid"])
    ]
    assert mem.merges == [(101, view["headRefOid"])]
    assert [body for n, body in mem.comments if n == 1] == [
        "drain anchor: implement-1" + STATUS_TAIL,
        "drain bundle: 1 (of 0 candidates)" + STATUS_TAIL,
    ]
    assert result.passed == []  # #1 left the ready listing when it was claimed
    assert Path(ctx.log_dir, f"{branch}-seam.log").exists(), (
        "the per-change command ran"
    )
    assert branch in read(sb.cleanup_log)
    assert not Path(gh_log).exists(), read(gh_log)


def test_noted_reads_back_comments_posted_to_the_in_memory_tracker(d, ctx):
    """`MemoryTracker.comment` lands on the issue, so `noted` round-trips without gh (#1879)."""
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(
        [mem_issue(5, ["in-progress"]), mem_issue(6, [])]
    )
    ctx.tracker.comment(5, f"{drain_config.ANCHOR_NOTE} implement-5")
    ctx.tracker.comment(5, f"{drain_config.BUNDLE_NOTE} 5 6 (of 9 candidates)")
    assert drain_claims.noted(ctx, 5) == {6}


def test_resumable_finds_an_anchor_posted_to_the_in_memory_tracker(d, ctx):
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker([mem_issue(5, ["in-progress"])])
    assert drain_claims.resumable(ctx, set()) is None
    ctx.tracker.comment(5, f"{drain_config.ANCHOR_NOTE} implement-5")
    assert drain_claims.resumable(ctx, set()) == (5, "ticket")


def test_relabel_and_closing_commit_run_on_the_in_memory_tracker(d, ctx):
    import tracker_core
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(
        [
            mem_issue(
                5,
                ["in-progress"],
                assignees=[{"login": "me"}],
                events=[{"event": "closed", "commit_id": "abc"}],
            ),
            mem_issue(6, [], events=[]),
        ]
    )
    drain_shell.relabel(ctx, 5, "ready-for-agent")
    assert (
        tracker_core.labels(ctx.tracker.issue(5)) == {"ready-for-agent"}
        and ctx.tracker.issue(5)["assignees"] == []
    )
    assert drain_finish.closing_commit(ctx, 5) == "abc"
    with pytest.raises(drain_errors.DrainError, match="no closed event"):
        drain_finish.closing_commit(ctx, 6)


def test_a_handed_ticket_ends_ready_for_human_and_not_ready_for_agent(
    d, ctx, monkeypatch
):
    """`hand_to_chris` leaves one state label: `ready-for-human`, with `ready-for-agent` gone."""
    import tracker_core
    import tracker_memory

    ctx.tracker = tracker_memory.MemoryTracker(
        [
            mem_issue(
                5, ["in-progress", "ready-for-agent"], assignees=[{"login": "me"}]
            ),
            mem_issue(
                6, ["in-progress", "ready-for-agent"], assignees=[{"login": "me"}]
            ),
        ]
    )
    monkeypatch.setattr(drain_dispatch, "stop_worker", lambda name: None)
    monkeypatch.setattr(drain_claims, "bundle_of", lambda ctx, anchor, kind: [5, 6])
    assert drain_work.hand_to_chris(ctx, 5, "boom.", drain_config.TICKET) == [5, 6]
    for n in (5, 6):
        assert tracker_core.labels(ctx.tracker.issue(n)) == {"ready-for-human"}


def test_stop_worker_swallows_a_pane_close_that_fails(d, monkeypatch):
    """A pane already gone makes `herdr pane close` exit non-zero: `stop_worker` is best effort."""
    import shellcmd

    monkeypatch.setattr(drain_dispatch, "agent_info", lambda name: {"pane_id": "p9"})
    seen = []

    def close(args, **kw):
        seen.append(args)
        raise shellcmd.CmdError("herdr pane close p9: pane not found")

    monkeypatch.setattr(shellcmd, "herdr", close)
    drain_dispatch.stop_worker("w")
    assert seen == [["pane", "close", "p9"]]
