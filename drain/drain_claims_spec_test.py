"""Tests for `drain`, `drain_claims_spec` cases. The seam and the sandbox: `drain/drain_sandbox.py`."""

from pathlib import Path

from drain_sandbox import SPEC


def test_an_anchor_note_that_names_another_ticket_or_is_malformed_is_not_resumed(sb):
    for note in (
        "drain anchor: spec-2",
        "drain anchor: implement-1 extra",
        "drain anchor: whatever",
    ):
        sb.write_state({1: {"labels": ["in-progress"]}}, comments=[["1", note]])
        sb.drain("--once", env={"HERDR_GONE": "1"})
        assert sb.dispatch_runs() == [], note
        assert sb.handed_comment(1) == [], note


def test_a_spec_whose_workspace_is_kept_is_not_picked_again(sb):
    sb.spec_state()
    Path(sb.repo, ".claude", "worktrees", "spec-1").mkdir(parents=True)
    r = sb.drain()
    assert "nothing to drain" in r.stdout


def keep_spec_workspace(sb, n=1):
    """The `spec-<n>` workspace a drain that stopped mid-spec leaves: its branch checked out
    under `.claude/worktrees`, its pane gone (`HERDR_GONE`)."""
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        f"spec-{n}",
        str(Path(sb.repo, ".claude", "worktrees", f"spec-{n}")),
        "origin/main",
    )


def test_a_rerun_resumes_a_spec_in_its_kept_workspace_and_reaches_its_pr_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1", "SPEC_SLICES": "2"})
    assert r.returncode == 0, r.stdout + r.stderr
    runs = sb.dispatch_runs()
    assert [c["n"] for c in runs] == ["1"]
    assert "--resume" in runs[0]["argv"], runs
    assert "resuming: #1 spec run restarted in its kept workspace" in r.stdout
    assert sb.handed_comment(1) == [], "a restart is no handoff"
    assert "handed to Chris" not in r.stdout
    assert "merged" in r.stdout


def test_a_spec_whose_restart_is_refused_stops_the_drain_and_stays_resumable_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1", "RESUME_REFUSE": "1"})
    assert r.returncode == 1
    assert "stopped: implement-dispatch --resume failed" in r.stdout
    assert sb.handed_comment(1) == [], "the environment's failure is no handoff"
    assert "ready-for-human" not in sb.labels(1)
    assert sb.labels(1) == ["spec", "in-progress"]


def test_a_spec_whose_pr_look_fails_stops_the_drain_and_is_never_handed_over_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1", "FAIL_PR_LIST": "1"})
    assert r.returncode == 1
    assert "stopped:" in r.stdout
    assert sb.dispatch_runs() == []
    assert sb.handed_comment(1) == []
    assert sb.labels(1) == ["spec", "in-progress"]


def test_a_spec_with_an_open_pr_and_no_pane_is_not_restarted_2131(sb):
    pr = {
        "number": 101,
        "url": "https://example.test/pull/101",
        "head": "0" * 40,
        "closes": [1, 2],
        "draft": False,
        "status": "CLEAN",
    }
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        prs={"spec-1": pr},
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == []
    assert "resuming:" not in r.stdout


def test_a_restart_whose_github_read_failed_passes_the_spec_over_and_keeps_it_resumable_2133(
    sb,
):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    keep_spec_workspace(sb)
    r = sb.drain(env={"HERDR_GONE": "1", "READ_FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed over: #1" in r.stdout
    assert "stopped:" not in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], "tried once, not in a loop"
    assert sb.handed_comment(1) == []
    assert sb.labels(1) == ["spec", "in-progress"]


def test_a_spec_with_no_kept_workspace_and_no_pane_is_still_handed_over_2131(sb):
    sb.write_state(
        {
            1: {**SPEC, "labels": ["spec", "in-progress"]},
            2: {"parent": 1, "labels": ["in-progress"]},
        },
        comments=[["1", "drain anchor: spec-1"]],
    )
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs() == []
    assert "the worker repo-spec-1 is gone" in sb.handed_comment(1)[0]


def test_a_spec_the_run_did_not_start_is_never_taken(sb):
    # A session's spec run: in-progress, no `drain anchor:` comment, and its
    # slices still read `slice` on the frontier.
    sb.write_state({1: {**SPEC, "labels": ["spec", "in-progress"]}, 2: {"parent": 1}})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert sb.dispatch_runs() == []


def test_anchor_may_name_a_spec(sb):
    sb.write_state({1: {}, 2: SPEC, 3: {"parent": 2}})
    r = sb.drain("--anchor", "2", "--once", env={"SPEC_SLICES": "3"})
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert sb.labels(1) == ["ready-for-agent"]
