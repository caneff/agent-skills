"""Tests for `drain_slices`: whether a ticket is a spec's slice, and the failures that read
can end in."""

import drain_errors
import drain_slices
import pytest
from drain_testlib import _barren_ctx, mem_issue


def test_a_ticket_whose_parent_is_a_spec_is_a_slice():
    issues = [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1),
        mem_issue(3, []),
        mem_issue(4, [], parent=3),
    ]
    ctx = _barren_ctx(issues)
    assert drain_slices.is_slice(ctx, issues[1]) is True
    assert drain_slices.is_slice(ctx, issues[2]) is False
    assert drain_slices.is_slice(ctx, issues[3]) is False, "a parent that is no spec"


def test_a_parent_naming_a_missing_issue_is_no_slice_and_stops_nothing():
    issue = mem_issue(2, [], body="Part of #99\n")
    ctx = _barren_ctx([issue], broken={"issue:99": "gh: Not Found (HTTP 404)"})
    assert drain_slices.is_slice(ctx, issue) is False


def test_a_parent_read_that_failed_for_another_reason_stops_the_drain():
    issue = mem_issue(2, [], parent=1)
    ctx = _barren_ctx([mem_issue(1, ["spec"]), issue], broken={"parent_link:2": "boom"})
    with pytest.raises(drain_errors.DrainError, match=r"parent of #2: .*boom"):
        drain_slices.is_slice(ctx, issue)


def test_a_spec_whose_sub_issues_come_back_empty_is_an_error_not_a_landed_spec():
    with pytest.raises(drain_errors.DrainError, match="came back empty"):
        drain_slices.slices_of(_barren_ctx([mem_issue(1, ["spec"])]), 1)
