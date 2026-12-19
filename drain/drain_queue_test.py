"""Tests for `drain`: what is ready and what is passed over. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

import drain_queue
from drain_sandbox import SPEC
from drain_testlib import _barren_ctx, mem_issue


def test_blocked_and_claimed_and_human_tickets_are_skipped(sb):
    sb.write_state(
        {
            1: {"body": "## Blocked by\n\n- #2\n"},
            2: {"labels": ["in-progress"]},
            3: {"labels": ["ready-for-agent", "ready-for-human"]},
            4: {},
        }
    )
    sb.drain("--max", "5")
    assert [c["n"] for c in sb.dispatch_runs()] == ["4"]


def test_a_ticket_taken_since_the_pick_is_not_claimed_over(sb):
    sb.write_state({1: {}, 2: {}})
    sb.drain("--once", env={"TAKE_AFTER_PICK": "1"})
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert "in-progress" in sb.labels(1)


def test_anchor_starts_the_bundle_from_that_ticket_and_only_the_first(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain("--anchor", "3", "--max", "2")
    assert r.returncode == 0, r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["3", "1"]
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["3"], ["1"]]


def test_anchor_that_is_not_ready_or_is_blocked_is_refused_before_any_work(sb):
    sb.write_state(
        {1: {}, 2: {"labels": ["in-progress"]}, 3: {"body": "## Blocked by\n\n- #1\n"}}
    )
    for n in ("2", "3", "9"):
        r = sb.drain("--anchor", n)
        assert r.returncode == 1, n
        assert f"--anchor #{n} is not an open, ready, unblocked ticket" in r.stdout
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent"]


def test_a_ready_slice_is_never_the_anchor_and_never_joins_a_bundle(sb):
    # A slice is built inside its spec run only, even one older than every
    # lone ticket and one the chooser asks for.
    spec = {"labels": ["spec"], "body": "the spec"}
    sb.write_state({1: {"parent": 9}, 2: {}, 3: {"parent": 9}, 4: {}, 9: spec})
    r = sb.drain("--once", env={"TAKE": "3"})
    assert r.returncode == 0, r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["2"]]
    prompt = sb.chooser_runs()[0]["prompt"]
    assert "#2 is the anchor" in prompt
    assert "- #4 ticket 4" in prompt
    assert "#1 " not in prompt
    assert "#3 " not in prompt
    assert sb.labels(1) == ["ready-for-agent"]
    assert sb.labels(3) == ["ready-for-agent"]
    r = sb.drain("--anchor", "3")
    assert r.returncode == 1
    assert "--anchor #3 is not an open, ready, unblocked ticket" in r.stdout


def test_a_barren_spec_names_each_blocked_slice_with_its_blockers_and_its_own_wording(
    d,
):
    issues = [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1, blockers=[7]),
        mem_issue(3, [], parent=1),
    ]
    ctx = _barren_ctx(issues)
    by_number = {i["number"]: i for i in issues}
    buckets = {
        "slice": [],
        "blocked": [{"number": 2, "blockers": [], "why": "native dependencies"}],
        "upstream": [],
        "unresolved": [{"number": 3, "blockers": [], "why": "no Blocked by"}],
    }
    why = drain_queue.barren_specs(ctx, by_number, buckets, {1})
    assert why == {
        1: "spec with no dispatchable slice: #2 blocked by #7; #3 blocker state unresolved: no Blocked by"
    }


def test_a_passed_over_blocked_entry_with_no_listed_blockers_names_its_native_blockers(
    d,
):
    issues = [mem_issue(1, [], blockers=[7]), mem_issue(7, [])]
    ctx = _barren_ctx(issues)
    buckets = {
        "blocked": [{"number": 1, "blockers": [], "why": "native dependencies"}],
        "upstream": [],
        "unresolved": [],
    }
    why = dict(drain_queue.passed_over(ctx, {i["number"]: i for i in issues}, buckets))
    assert why[1] == "blocked by #7"


def test_a_barren_spec_whose_slice_parents_cannot_be_read_does_not_claim_it_has_no_slice(
    d,
):
    issues = [mem_issue(1, ["spec"]), mem_issue(2, [], parent=1)]
    ctx = _barren_ctx(issues, broken={"parent_link:2": "boom"})
    buckets = {
        "slice": [],
        "blocked": [{"number": 2, "blockers": [3], "why": ""}],
        "upstream": [],
        "unresolved": [],
    }
    why = drain_queue.barren_specs(ctx, {i["number"]: i for i in issues}, buckets, {1})
    assert (
        "could not be read" in why[1]
        and "#2" in why[1]
        and "has no ready slice" not in why[1]
    )


def test_anchor_naming_a_barren_spec_is_refused_with_the_pass_over_reason(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            9: {"labels": []},
        }
    )
    r = sb.drain("--anchor", "1", "--once")
    assert "--anchor #1 is passed over: spec with no dispatchable slice" in (
        r.stdout + r.stderr
    )
    assert sb.dispatch_runs() == []


def test_an_upstream_entry_is_held_and_named_like_a_blocked_one_2485(d):
    issues = [mem_issue(1, ["spec"]), mem_issue(2, [], parent=1)]
    ctx = _barren_ctx(issues)
    by_number = {i["number"]: i for i in issues}
    buckets = {
        "slice": [],
        "blocked": [],
        "upstream": [{"number": 2, "blockers": [7], "why": ""}],
        "unresolved": [],
    }
    assert drain_queue.barren_specs(ctx, by_number, buckets, {1}) == {
        1: "spec with no dispatchable slice: #2 blocked by #7"
    }
    assert dict(drain_queue.passed_over(ctx, by_number, buckets))[2] == "blocked by #7"


def test_a_passed_over_entry_names_a_native_blocker_in_another_repo_by_its_repo():
    issues = [mem_issue(1, [], blockers=[7, "caneff/sudoku-kit#179"]), mem_issue(7, [])]
    ctx = _barren_ctx(issues)
    buckets = {
        "blocked": [{"number": 1, "blockers": [], "why": "native dependencies"}],
        "upstream": [],
        "unresolved": [],
    }
    why = dict(drain_queue.passed_over(ctx, {i["number"]: i for i in issues}, buckets))
    assert why[1] == "blocked by #7, caneff/sudoku-kit#179", why


def test_the_cross_spec_walk_skips_a_foreign_native_blocker(d):
    issues = [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1, blockers=["caneff/sudoku-kit#179"]),
    ]
    ctx = _barren_ctx(issues)
    buckets = {
        "blocked": [{"number": 2, "blockers": [], "why": "native dependencies"}],
        "upstream": [],
    }
    out, failed = drain_queue.upstream_specs(
        ctx, {i["number"]: i for i in issues}, buckets, {1}
    )
    assert out == {} and failed == {}, (out, failed)
