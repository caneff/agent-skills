"""Tests for `drain`: anchors, resume of claimed work and what drain never adopts. The seam
and the sandbox: `drain/drain_sandbox.py`.

(Also: Tests for `drain`: resume of a spec run. The seam and the sandbox:)
"""

import types
from pathlib import Path

import drain_claims
import pytest
from drain_sandbox import HERE, SPEC, STATUS_TAIL, read, write
from drain_testlib import rendered


@pytest.mark.parametrize(
    "env",
    [{"TAKE": "2"}, {"CHOOSER_FAIL": "1"}],
    ids=["bundle", "chooser-failed"],
)
def test_the_notes_drain_posts_never_render_as_ticket_text(sb, env):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env=env)
    posted = [b for _, b in sb.raw_state()["comments"]]
    assert any(b.startswith("drain anchor:") for b in posted), posted
    assert any(b.startswith("drain bundle:") for b in posted), posted
    assert rendered(posted) == "BODY\n"


def test_a_hand_over_note_never_renders_as_ticket_text(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[["1", "drain anchor: implement-1" + STATUS_TAIL]],
    )
    sb.drain("--once", env={"HERDR_GONE": "1"})
    posted = [b for _, b in sb.raw_state()["comments"]]
    assert any(b.startswith("drain could not land") for b in posted), (
        "a marked anchor note is still resumed, then handed over"
    )
    assert rendered(posted) == "BODY\n"


def test_a_chooser_past_its_wall_clock_bundles_the_anchor_alone_and_says_why(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain(
        "--once", env={"CHOOSER_SLEEP": "1", "TAKE": "2", "DRAIN_CHOOSER_SECONDS": "1"}
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert sb.dispatch_runs()[0]["tickets"] == ["1"]
    assert any(
        "drain chooser: #1 alone: " in b and "wall clock" in b
        for i, b in sb.state()["comments"]
        if i == "1"
    ), sb.state()["comments"]


def test_a_merged_ticket_the_open_list_still_carries_is_not_resumed(sb):
    sb.write_state({1: {}})
    r = sb.drain("--max", "3", env={"STALE_LISTING": "1"})
    assert r.returncode == 0, r.stderr
    assert len(sb.dispatch_runs()) == 1
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert len(sb.ended_lines(r)) == 1, r.stdout
    assert "landed on main, no PR" not in r.stdout


def test_a_closed_ticket_the_open_list_carries_is_not_resumed_by_a_fresh_run(sb):
    sb.write_state(
        {1: {"state": "closed", "labels": ["in-progress"]}, 2: {}},
        comments=[["1", "drain anchor: implement-1"]],
    )
    r = sb.drain("--once", env={"STALE_LISTING": "1"})
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[2]]


def test_an_open_ticket_the_list_carries_after_losing_in_progress_is_not_resumed(sb):
    sb.write_state(
        {1: {"labels": []}, 2: {}}, comments=[["1", "drain anchor: implement-1"]]
    )
    r = sb.drain("--once", env={"STALE_LABELS": "1"})
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout


def test_an_anchor_this_run_ended_is_not_resumed_even_when_its_reread_is_stale(sb):
    sb.write_state({1: {}})
    r = sb.drain("--max", "3", env={"STALE_LISTING": "1", "STALE_VIEW": "1"})
    assert r.returncode == 0, r.stderr
    assert len(sb.ended_lines(r)) == 1, r.stdout
    assert "landed on main, no PR" not in r.stdout


def test_a_rerun_checks_an_open_pr_without_rebuilding(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}}, comments=[["1", "drain anchor: implement-1"]]
    )
    wt = sb.worktree(1)
    sb.git(sb.repo, "worktree", "add", "-q", "-b", "implement-1", wt, "origin/main")
    write(Path(wt, "w.txt"), "w\n")
    sb.git(wt, "add", ".")
    sb.git(wt, "commit", "-qm", "worker commit")
    sb.git(wt, "push", "-q", "origin", "HEAD:implement-1")
    st = sb.state()
    st["prs"]["implement-1"] = {
        "number": 101,
        "url": "https://example.test/pull/101",
        "closes": [1],
        "head": sb.git(wt, "rev-parse", "HEAD"),
        "draft": False,
        "status": "CLEAN",
        "body": "Door: two-way: nothing",
    }
    sb.save(st)
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    assert sb.dispatch_runs() == []
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_live_workers_ticket_is_not_adopted(sb):
    # In-progress with a worktree, but no drain anchor comment: a worker
    # `implement-dispatch` started. drain leaves it and takes ticket 2.
    sb.write_state({1: {"labels": ["in-progress"]}, 2: {}})
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert sb.labels(1) == ["in-progress"]


def test_a_ticket_drain_handed_to_chris_is_not_adopted_when_it_is_readied_again(sb):
    sb.write_state(
        {1: {"labels": ["in-progress"]}},
        comments=[
            ["1", "drain anchor: implement-1"],
            ["1", "drain could not land this ticket (x)"],
        ],
    )
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-1",
        sb.worktree(1),
        "origin/main",
    )
    sb.drain("--once")
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["in-progress"]


def test_a_failed_claim_comment_leaves_the_ticket_ready(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"FAIL_VERB": "comment"})
    assert sb.labels(1) == ["ready-for-agent"]
    assert "stopped:" in r.stdout


def test_a_pr_closing_a_ticket_the_bundle_comment_does_not_name_is_a_failed_build(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"EXTRA_CLOSE": "2"})
    assert "merged" not in sb.state()
    assert "which no drain bundle: comment on #1 names" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)
    assert "ready-for-human" not in sb.labels(2), "drain never claimed it (#2301)"


def test_a_ticket_another_worker_holds_is_not_touched_by_a_merge(sb):
    sb.write_state({1: {}, 2: {}, 3: {"labels": ["in-progress"], "assignees": ["me"]}})
    sb.drain("--once", env={"TAKE": "2"})
    assert sb.state()["merged"][0][0] == [1, 2]
    assert sb.labels(3) == ["in-progress"]
    assert sb.state()["issues"]["3"]["assignees"] == ["me"]


def test_the_lock_name_matches_implement_dispatch(sb, tmp_path, monkeypatch):
    # drain cannot import the Rust it mirrors; this pins what it copies.
    modules = sorted(
        Path(HERE, "..", "flow", "lane", "src", "bin", "implement_dispatch").rglob(
            "*.rs"
        )
    )
    assert modules, "no implement_dispatch source to read"
    source = "\n".join(read(str(m)) for m in modules)

    # The lock drain takes is the path implement-dispatch formats, not a
    # name only the test knows: run drain's own lock under a scratch HOME and
    # compare the file it creates with the Rust format string.
    assert "{}/.implement-dispatch-claim-{}.lock" in source
    assert "slug.replace('/', \"__\")" in source

    home = tmp_path / "lock-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    with drain_claims.claim_lock(types.SimpleNamespace(repo="owner/name")):
        pass
    assert Path(home, ".implement-dispatch-claim-owner__name.lock").exists()


def test_refuses_a_repo_the_user_does_not_own(sb):
    sb.write_state({1: {}})
    sb.set_origin("someone-else/repo")
    r = sb.drain("--once")
    assert r.returncode != 0
    assert "Traceback" not in r.stderr, r.stderr
    assert sb.dispatch_runs() == []
    assert "someone-else" in r.stderr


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
    assert any(
        "Resumed run" in c[3] for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]
    ), "the host was handed the spec run's resume brief"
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
    assert "stopped: the host session repo-host took no prompt" in r.stdout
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
    assert "the worker repo-host is gone" in sb.handed_comment(1)[0]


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
