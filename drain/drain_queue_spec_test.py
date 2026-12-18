"""Tests for `drain`: which spec parents are picked. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from pathlib import Path

import drain_queue
import pytest
from drain_sandbox import SPEC, read
from drain_testlib import (
    _UPSTREAM_BUCKETS,
    _barren_ctx,
    _cross_spec_state,
    _upstream_issues,
    mem_issue,
)


def test_a_queue_of_one_spec_and_its_slices_is_dispatched_as_a_spec_run_and_merged(sb):
    sb.spec_state()
    r = sb.drain("--once", env={"SPEC_SLICES": "2 3"})
    assert r.returncode == 0, r.stderr
    assert [c["argv"] for c in sb.dispatch_runs()] == [
        ["--repo", sb.repo, "--spec", "1"]
    ]
    assert sb.chooser_runs() == [], "a spec's slices are its own bundle: no chooser"
    st = sb.state()
    assert [i["state"] for i in st["issues"].values()] == ["closed"] * 3
    assert ["1", "drain anchor: spec-1"] in st["comments"]
    assert "spec-1" in read(sb.cleanup_log)
    assert ["agent", "get", "repo-host"] in sb.herdr_calls()
    assert "bundle started: #1 ticket 1  host session repo-host" in r.stdout
    assert "merged:\n  #1 #2 #3  https://example.test/pull/101" in r.stdout


def test_the_lowest_numbered_unit_goes_first_whether_a_ticket_or_a_spec(sb):
    sb.write_state({1: {}, 2: SPEC, 3: {"parent": 2}, 4: {"parent": 2}, 5: {}})
    r = sb.drain(env={"SPEC_SLICES": "3 4"})
    assert r.returncode == 0, r.stderr
    runs = sb.dispatch_runs()
    assert [c["n"] for c in runs] == ["1", "2", "5"]
    assert ["--spec" in c["argv"] for c in runs] == [False, True, False]
    prompt = sb.chooser_runs()[0]["prompt"]
    assert "#2 " not in prompt
    assert "#3 " not in prompt


def test_a_spec_without_the_ready_label_is_not_dispatched(sb):
    # `implement-dispatch --spec` refuses a spec that is not `ready-for-agent`.
    sb.write_state({1: {"labels": ["spec"]}, 2: {"parent": 1}, 3: {"parent": 1}})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert "waiting: ready slices of spec #1, which drain cannot start" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_slice_of_a_closed_spec_is_named_not_left_behind(sb):
    # The slice reads `stranded`, and drain says so beside `waiting:`.
    sb.write_state({1: {**SPEC, "state": "closed"}, 2: {"parent": 1}})
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert "stranded: #2" in r.stdout
    assert "closed" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_stranded_slice_is_named_even_when_another_ticket_is_started(sb):
    sb.write_state({1: {**SPEC, "state": "closed"}, 2: {"parent": 1}, 3: {}})
    r = sb.drain("--once")
    assert "stranded: #2" in r.stdout
    assert r.stdout.count("stranded: #2") == 1


def test_a_blocked_spec_is_not_dispatched(sb):
    sb.write_state(
        {
            1: {**SPEC, "body": "## Blocked by\n\n- #9\n"},
            2: {"parent": 1},
            9: {"labels": []},
        }
    )
    r = sb.drain()
    assert "nothing to drain" in r.stdout
    assert sb.dispatch_runs() == []


def test_a_spec_whose_only_slice_is_blocked_is_passed_over_not_anchored(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            9: {"labels": []},
        }
    )
    r = sb.drain()
    assert sb.dispatch_runs() == []
    assert (
        "passed over: #1 spec with no dispatchable slice: #2 blocked by #9" in r.stdout
    )
    assert "drain anchor: spec-1" not in [b for _, b in sb.state()["comments"]]


def test_a_spec_waiting_on_another_specs_unlanded_branch_anchors_the_blocking_spec_first_2166(
    sb,
):
    _cross_spec_state(sb, SPEC)
    sb.drain("--once")
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["20"]


def test_a_spec_blocked_by_an_open_slice_that_is_not_landed_anywhere_still_anchors_2166(
    sb,
):
    _cross_spec_state(sb, SPEC, landed=False)
    sb.drain("--once")
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["10"]


def test_a_spec_whose_blocking_spec_cannot_start_is_passed_over_naming_it_2166(sb):
    _cross_spec_state(sb, {"labels": ["spec"]})
    r = sb.drain()
    assert sb.dispatch_runs() == []
    assert any(
        l.startswith("passed over: #10 ") and "#20" in l and "spec-20" in l
        for l in r.stdout.splitlines()
    ), r.stdout
    assert "waiting: ready slices of spec #10" not in r.stdout


def test_anchor_naming_a_spec_held_by_another_specs_branch_is_refused_2166(sb):
    _cross_spec_state(sb, {"labels": ["spec"]})
    r = sb.drain("--anchor", "10", "--once")
    assert "--anchor #10 is passed over:" in r.stdout + r.stderr
    assert sb.dispatch_runs() == []


def test_a_native_blocker_landed_on_the_slices_own_spec_branch_is_not_an_upstream_spec_2166(
    d,
):
    issues = [
        mem_issue(1, ["spec"]),
        mem_issue(2, [], parent=1),
        mem_issue(3, [], parent=1, blockers=[2]),
    ]
    ctx = _barren_ctx(issues)
    ctx.tracker._merged = {"spec-1": ["Closes #2"]}
    buckets = {
        "upstream": [],
        "blocked": [{"number": 3, "blockers": [], "why": "native dependencies"}],
    }
    assert drain_queue.upstream_specs(
        ctx, {i["number"]: i for i in issues}, buckets, {1}
    ) == (
        {},
        {},
    )


def test_a_native_blocker_landed_on_another_specs_branch_is_an_upstream_spec_2166(d):
    ctx = _barren_ctx(_upstream_issues())
    ctx.tracker._merged = {"spec-4": ["Closes #3"]}
    by_number = {i["number"]: i for i in _upstream_issues()}
    got = drain_queue.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1})
    assert got == ({1: {4: [2]}}, {})


@pytest.mark.parametrize("op", ["native_blockers:2", "merged_bodies:spec-4", "issue"])
def test_an_unreadable_blocker_holds_that_spec_instead_of_anchoring_it_2166(d, op):
    ctx = _barren_ctx(_upstream_issues(), broken={op: "boom"})
    ctx.tracker._merged = {"spec-4": ["Closes #3"]}
    by_number = {i["number"]: i for i in _upstream_issues()}
    out, failed = drain_queue.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1})
    assert out == {} and "boom" in failed[1] and "#2" in failed[1]


def test_a_blocked_ticket_whose_parent_is_malformed_does_not_hold_the_specs_2166(d):
    issues = _upstream_issues()
    issues[1] = mem_issue(2, [], blockers=[3], body="Part of other/repo#12\n")
    ctx = _barren_ctx(issues)
    by_number = {i["number"]: i for i in issues}
    assert drain_queue.upstream_specs(ctx, by_number, _UPSTREAM_BUCKETS, {1}) == (
        {},
        {},
    )


def test_an_upstream_spec_with_a_kept_workspace_does_not_let_the_spec_anchor_2166(sb):
    _cross_spec_state(sb, SPEC)
    Path(sb.repo, ".claude", "worktrees", "spec-20").mkdir(parents=True)
    r = sb.drain()
    assert sb.dispatch_runs() == []
    assert any(
        l.startswith("passed over: #10 ") and "workspace is kept" in l
        for l in r.stdout.splitlines()
    ), r.stdout


def test_a_spec_with_no_slice_at_all_is_passed_over_and_the_drain_goes_on(sb):
    sb.write_state({1: SPEC, 3: {}})
    r = sb.drain("--once")
    assert r.returncode == 0, r.stderr
    assert (
        "passed over: #1 spec with no dispatchable slice (it has no ready slice)"
        in r.stdout
    )
    assert [c["argv"][-1] for c in sb.dispatch_runs()] == ["3"], (
        "the ticket behind it still runs"
    )


def test_a_spec_with_one_unblocked_slice_beside_a_blocked_one_is_anchored(sb):
    sb.write_state(
        {
            1: SPEC,
            2: {"parent": 1},
            3: {"parent": 1, "body": "## Blocked by\n\n- #9\n"},
            9: {"labels": []},
        }
    )
    sb.drain("--once")
    assert [c["argv"] for c in sb.dispatch_runs()] == [
        ["--repo", sb.repo, "--spec", "1"]
    ]


def test_backend_agy_passes_over_spec_parents_and_drains_plain_tickets(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}, 3: {}})
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed over: #1 spec runs are not supported on --backend agy" in r.stdout
    assert "waiting: ready slices of spec #1" not in r.stdout
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["3"]]
    assert [m[0] for m in sb.state()["merged"]] == [[3]]
    assert not any("drain anchor: spec-1" in b for _, b in sb.state()["comments"])


def test_backend_agy_refuses_anchor_naming_a_spec_before_claiming(sb):
    sb.write_state({1: SPEC, 2: {"parent": 1}})
    r = sb.drain("--backend", "agy", "--anchor", "1", "--once")
    assert r.returncode == 1
    assert (
        "--anchor #1 is passed over: spec runs are not supported on --backend agy"
        in (r.stdout + r.stderr)
    )
    assert sb.dispatch_runs() == []
    assert sb.labels(1) == ["ready-for-agent", "spec"]
    assert not any("drain anchor:" in b for _, b in sb.state()["comments"])


def test_backend_agy_does_not_resume_an_in_progress_spec_parent(sb):
    sb.write_state(
        {1: {**SPEC, "labels": ["in-progress", "spec"]}, 2: {"parent": 1}, 3: {}},
        comments=[["1", "drain anchor: spec-1"]],
    )
    r = sb.drain("--backend", "agy", "--once")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["3"]]
