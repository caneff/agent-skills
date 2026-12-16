"""Tests for `drain`: which tickets drain may claim, relabel or record, and in what order
(#2301, #2302). The seam and the sandbox: `drain/drain_sandbox.py`.
"""

import drain_claims
import drain_config
import drain_errors
import drain_queue
import drain_shell
import drain_work
import pytest
from drain_sandbox import SPEC
from drain_testlib import (
    _UPSTREAM_BUCKETS,
    _barren_ctx,
    _cross_spec_state,
    _upstream_issues,
    mem_issue,
    rendered,
)

import drain

# --- #2301: tickets drain never claimed, and the order drain/CONTRACT.md promises -----------------


def hand_dispatch(sb, n):
    """Chris starts ticket `n` by hand: `implement-dispatch` claims it and posts no drain note."""
    st = sb.state()
    issue = st["issues"][str(n)]
    issue["labels"] = ["in-progress"]
    issue["assignees"] = ["me"]
    sb.save(st)


@pytest.mark.parametrize(
    "env",
    [
        {"DISPATCH_REFUSE": "1"},
        {"READ_FAIL_TICKETS": "1"},
    ],
    ids=["refused", "exit-75"],
)
def test_a_hand_dispatched_ticket_is_not_taken_over_for_the_note_of_a_dispatch_that_claimed_nothing_2301(
    sb, env
):
    sb.write_state({1: {}})
    sb.drain("--once", env=env)
    assert sb.labels(1) == ["ready-for-agent"], "the dispatch claimed nothing"
    hand_dispatch(sb, 1)
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.dispatch_runs()[1:] == [], "no second dispatch, no resume"
    assert sb.labels(1) == ["in-progress"], "left to the session that claimed it"
    assert sb.handed_comment(1) == []


def test_a_note_for_a_dispatch_that_claimed_nothing_does_not_hide_the_ticket_from_a_later_pick_2301(
    sb,
):
    sb.write_state({1: {}})
    sb.drain("--once", env={"DISPATCH_REFUSE": "1"})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_failed_bundle_never_relabels_a_ticket_only_the_pr_names_2301(sb):
    # Ticket 9 is another session's claim. The worker's PR says `Closes #9` but no
    # `drain bundle:` comment names it, so drain never claimed it.
    sb.write_state({1: {}, 9: {"labels": ["in-progress"], "assignees": ["me"]}})
    sb.drain("--once", env={"EXTRA_CLOSE": "9"})
    assert "which no drain bundle: comment on #1 names" in sb.handed_comment(1)[0]
    assert "ready-for-human" in sb.labels(1)
    assert sb.labels(9) == ["in-progress"]
    assert sb.handed_comment(9) == []


def test_a_ticket_with_a_kept_workspace_is_never_bundled_with_another_2301(sb):
    sb.write_state({1: {}, 2: {}})
    sb.git(
        sb.repo,
        "worktree",
        "add",
        "-q",
        "-b",
        "implement-2",
        sb.worktree(2),
        "origin/main",
    )
    r = sb.drain("--once", env={"TAKE": "2"})
    assert r.returncode == 0, r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["1"]]
    assert sb.chooser_runs() == [], (
        "ticket 2 is not even offered, so nothing is left to choose"
    )
    assert sb.labels(2) == ["ready-for-agent"]


def test_anchor_on_a_spec_that_waits_on_an_upstream_spec_is_refused_2301(sb):
    _cross_spec_state(sb, SPEC)
    r = sb.drain("--anchor", "10", "--once")
    assert r.returncode == 1
    assert "Traceback" not in r.stderr, r.stderr
    assert "--anchor #10 waits on spec #20" in r.stdout + r.stderr
    assert sb.dispatch_runs() == []


def test_anchor_on_the_upstream_spec_itself_is_still_taken_2301(sb):
    _cross_spec_state(sb, SPEC)
    sb.drain("--anchor", "20", "--once")
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["20"]


def test_a_wanted_anchor_whose_dispatch_exits_75_stops_the_drain_and_builds_no_other_ticket_2301(
    sb,
):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--anchor", "2", "--once", env={"READ_FAIL_TICKETS": "2"})
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"], r.stdout
    assert "--anchor #2 could not be dispatched" in r.stdout
    assert sb.labels(1) == ["ready-for-agent"]


def test_a_wanted_anchor_claimed_since_the_pick_stops_the_drain_2301(monkeypatch):
    monkeypatch.setattr(drain_shell, "say", lambda text: None)
    monkeypatch.setattr(drain_claims, "resumable", lambda ctx, ended: None)
    monkeypatch.setattr(
        drain_work,
        "survey",
        lambda ctx, retry=True: (
            [(2, "t", drain_config.TICKET)],
            [],
            [],
            [(2, "t", drain_config.TICKET)],
            [],
            {},
        ),
    )
    monkeypatch.setattr(drain_claims, "note_anchor", lambda ctx, anchor, kind: False)
    prog = drain.Progress(2)
    with pytest.raises(
        drain_errors.DrainStop, match="--anchor #2 could not be claimed"
    ):
        drain.next_anchor(None, prog)


def test_a_transient_parent_read_failure_stops_the_drain_but_a_malformed_parent_is_skipped_2301(
    d,
):
    by_number = {i["number"]: i for i in _upstream_issues()}
    ctx = _barren_ctx(_upstream_issues(), broken={"parent_link:2": "boom"})
    with pytest.raises(drain_errors.DrainError, match=r"parent of #2.*boom"):
        drain_queue.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1})
    assert drain_queue.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, set()) == (
        {},
        {},
    ), "no queued spec, nothing to check"


def test_a_parent_naming_a_missing_issue_is_malformed_not_transient_2301(d):
    issues = _upstream_issues()
    issues[1] = mem_issue(2, [], blockers=[3], body="Part of #99\n")
    ctx = _barren_ctx(issues, broken={"issue:99": "gh: Not Found (HTTP 404)"})
    by_number = {i["number"]: i for i in issues}
    assert drain_queue.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1}) == (
        {},
        {},
    )


# --- #2302: a spec's slices when the spec ends ---------------------------------------------------

SPEC_ENDS = {
    "SPEC_SLICES": "2 3",
    "FAIL_TICKETS": "1",  # the spec run opens no PR
    "HERDR_WORKING_POLLS": "2",
    "CLOSE_AT": "2",
}


def test_a_spec_closed_with_no_pr_is_recorded_with_the_slices_it_held_2302(sb):
    sb.spec_state()
    r = sb.drain("--once", env={**SPEC_ENDS, "CLOSE_ISSUES": "1 2 3"})
    assert r.returncode == 0, r.stdout + r.stderr
    ended = sb.ended_lines(r)
    assert len(ended) == 1 and all(f"#{n}" in ended[0] for n in (1, 2, 3)), r.stdout


def test_a_spec_closed_with_no_pr_counts_every_ticket_it_held_toward_max_2302(sb):
    sb.spec_state(slices=(2,), extra={5: {}})
    r = sb.drain(
        "--max",
        "2",
        env={**SPEC_ENDS, "SPEC_SLICES": "2", "CLOSE_ISSUES": "1 2"},
    )
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"], (
        "spec + slice reach --max 2: ticket 5 is not built\n" + r.stdout
    )


def test_a_slice_still_open_when_its_spec_closes_is_handed_over_and_its_pane_closed_2302(
    sb,
):
    sb.spec_state()
    r = sb.drain("--once", env={**SPEC_ENDS, "CLOSE_ISSUES": "1 2"})
    assert "ready-for-human" in sb.labels(3), r.stdout
    assert "in-progress" not in sb.labels(3)
    assert ["agent", "get", "repo-3"] in sb.herdr_calls()
    assert len([c for c in sb.herdr_calls() if c[:2] == ["pane", "close"]]) == 1


def test_an_unreadable_slice_parent_at_handoff_is_said_not_dropped_2302(sb):
    sb.spec_state()
    sb.drain(
        "--once",
        env={"SPEC_SLICES": "2 3", "FAIL_TICKETS": "1", "FAIL_PARENT": "3"},
    )
    assert "ready-for-human" in sb.labels(1)
    comment = sb.handed_comment(1)[0]
    assert "#3" in comment and "could not be read" in comment, comment


def test_claimed_slices_skips_a_malformed_parent_but_not_a_transient_failure_2302(
    d, ctx
):
    import tracker_memory

    mem = tracker_memory.MemoryTracker(
        [
            mem_issue(1, ["spec", "in-progress"]),
            mem_issue(2, ["in-progress"], parent=1),
            mem_issue(3, ["in-progress"], body="Part of other/repo#12\n"),
        ]
    )
    ctx.tracker = mem
    assert drain_claims.claimed_slices(ctx, 1) == [2], (
        "ticket 3's parent is malformed: not this spec's"
    )
    drain_claims._PARENTS.clear()
    ctx.tracker = tracker_memory.MemoryTracker(
        [
            mem_issue(1, ["spec", "in-progress"]),
            mem_issue(2, ["in-progress"], parent=1),
        ],
        broken={"parent_link:2": "boom"},
    )
    with pytest.raises(drain_errors.DrainError, match="boom"):
        drain_claims.claimed_slices(ctx, 1)


def test_anchor_on_a_downstream_spec_is_refused_before_a_resumable_bundle_is_taken_2301(
    sb,
):
    _cross_spec_state(sb, SPEC)
    st = sb.state()
    st["issues"]["30"] = {
        "title": "t",
        "state": "open",
        "body": "x",
        "labels": ["in-progress"],
    }
    st["comments"] = [["30", "drain anchor: implement-30"]]
    sb.save(st)
    r = sb.drain("--anchor", "10", "--once", env={"HERDR_GONE": "1"})
    assert "--anchor #10 waits on spec #20" in r.stdout + r.stderr
    assert sb.dispatch_runs() == [] and sb.handed_comment(30) == []


def test_a_failed_wait_for_a_slot_withdraws_the_anchor_note_2301(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"AT_CAP_TIMES": "9", "AWAIT_FAIL": "1"})
    posted = [b for _, b in sb.raw_state()["comments"]]
    assert any(b.startswith("drain anchor withdrawn:") for b in posted), posted
    assert rendered(posted) == "BODY\n"
    hand_dispatch(sb, 1)
    sb.drain("--once", env={"HERDR_GONE": "1"})
    assert sb.labels(1) == ["in-progress"] and sb.handed_comment(1) == []
