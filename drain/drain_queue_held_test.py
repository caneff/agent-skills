"""Tests for `drain`: specs held by a slice that waits on a person. The seam and the
sandbox: `drain/drain_sandbox.py`.
"""

import drain_errors
import drain_queue
import pytest
from drain_sandbox import SPEC
from drain_testlib import _barren_ctx, mem_issue

HUMAN_SLICE = {
    "parent": 1,
    "labels": ["ready-for-human"],
}  # no ready-for-agent: the shape to-tickets gives it


def test_a_spec_with_a_ready_for_human_slice_is_passed_over_not_anchored_and_the_drain_goes_on(
    sb,
):
    sb.write_state({1: SPEC, 2: {"parent": 1}, 3: HUMAN_SLICE, 4: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    assert "passed over: #1 slice #3 is ready-for-human" in r.stdout.splitlines()
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["4"], (
        "the ticket behind it still runs"
    )
    assert "drain anchor: spec-1" not in [b for _, b in sb.state()["comments"]]


def test_a_spec_names_every_ready_for_human_slice(sb):
    sb.write_state({1: SPEC, 2: {**HUMAN_SLICE}, 3: {**HUMAN_SLICE}})
    r = sb.drain()
    assert "passed over: #1 slices #2, #3 are ready-for-human" in r.stdout.splitlines()
    assert sb.dispatch_runs() == []


def test_a_blocked_ready_for_human_slice_still_holds_its_spec_and_the_spec_is_not_waiting(
    sb,
):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: {**HUMAN_SLICE, "body": "## Blocked by\n\n- #2\n"},
        }
    )
    r = sb.drain()
    assert "passed over: #1 slice #3 is ready-for-human" in r.stdout.splitlines()
    assert "waiting:" not in r.stdout
    assert sb.dispatch_runs() == []


def test_a_ready_for_human_slice_that_cannot_be_read_stops_the_drain_not_anchors_the_spec(
    d,
):
    ctx = _barren_ctx(
        [mem_issue(1, ["spec"]), mem_issue(2, ["ready-for-human"], parent=1)],
        broken={"parent_link:2": "boom"},
    )
    with pytest.raises(
        drain_errors.DrainError, match=r"ready-for-human slices: .*boom"
    ):
        drain_queue.human_held_specs(ctx, {1})


def test_anchor_naming_a_spec_with_a_ready_for_human_slice_is_refused(sb):
    sb.write_state({1: SPEC, 2: HUMAN_SLICE})
    r = sb.drain("--anchor", "1", "--once")
    assert "--anchor #1 is passed over: slice #2 is ready-for-human" in (
        r.stdout + r.stderr
    )
    assert sb.dispatch_runs() == []


NEEDS_INFO_SLICE = {"parent": 1, "labels": ["needs-info"]}


def test_a_spec_whose_one_open_slice_is_needs_info_is_passed_over_and_not_dispatched(
    sb,
):
    sb.write_state({1: SPEC, 3: NEEDS_INFO_SLICE})
    r = sb.drain()
    assert "passed over: #1 slice #3 is needs-info" in r.stdout.splitlines()
    assert sb.dispatch_runs() == []


def test_the_same_spec_with_that_slice_ready_for_agent_is_dispatched(sb):
    sb.write_state({1: SPEC, 3: {**NEEDS_INFO_SLICE, "labels": ["ready-for-agent"]}})
    sb.drain("--once")
    assert [c["argv"] for c in sb.dispatch_runs()] == [
        ["--repo", sb.repo, "--controller", "drain", "--spec", "1"]
    ]


def test_a_needs_info_slice_holds_its_spec_beside_a_ready_one(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}, 3: NEEDS_INFO_SLICE, 4: {}})
    r = sb.drain("--once")
    assert "passed over: #1 slice #3 is needs-info" in r.stdout.splitlines()
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["4"]


def test_a_spec_held_by_both_labels_names_each(d):
    ctx = _barren_ctx(
        [
            mem_issue(1, ["spec"]),
            mem_issue(2, ["ready-for-human"], parent=1),
            # newest first, as GitHub lists them
            mem_issue(4, ["needs-info"], parent=1),
            mem_issue(3, ["needs-info"], parent=1),
        ]
    )
    assert drain_queue.human_held_specs(ctx, {1}) == {
        1: "slice #2 is ready-for-human; slices #3, #4 are needs-info"
    }


def test_a_needs_info_slice_that_cannot_be_read_stops_the_drain(d):
    ctx = _barren_ctx(
        [mem_issue(1, ["spec"]), mem_issue(2, ["needs-info"], parent=1)],
        broken={"parent_link:2": "boom"},
    )
    with pytest.raises(drain_errors.DrainError, match=r"needs-info slices: .*boom"):
        drain_queue.human_held_specs(ctx, {1})


def test_a_ready_for_human_issue_with_an_unreadable_parent_line_still_stops_the_drain(
    d,
):
    ctx = _barren_ctx(
        [
            mem_issue(1, ["spec"]),
            mem_issue(2, ["ready-for-human"], body="## Parent\n\nthe big one\n"),
        ]
    )
    with pytest.raises(
        drain_errors.DrainError, match=r"ready-for-human slices: .*the big one"
    ):
        drain_queue.human_held_specs(ctx, {1})


def test_an_unrelated_needs_info_draft_with_an_unreadable_parent_line_holds_nothing(d):
    ctx = _barren_ctx(
        [
            mem_issue(1, ["spec"]),
            mem_issue(2, ["needs-info"], body="## Parent\n\nthe big one\n"),
            mem_issue(3, ["needs-info"], parent=1),
        ]
    )
    assert drain_queue.human_held_specs(ctx, {1}) == {1: "slice #3 is needs-info"}
