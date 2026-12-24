"""Tests for `drain`: a ready ticket whose branch has an open PR is not dispatched whatever its
notes say, and a dispatch refusal passes one ticket over, not the run (#3210). The seam and
the sandbox: `drain/drain_sandbox.py`.
"""

import pytest
from drain_testlib import mem_issue
from drain_work_handoff_test import HANDED, add_worktree, push_open_pr

import drain

WITHDRAWN = "drain anchor withdrawn: no claim followed"


def after_a_failed_run(n):
    """Ticket `n`'s notes: handed to Chris, then two runs whose dispatch claimed nothing."""
    anchor = f"drain anchor: implement-{n}"
    return [
        [str(n), body]
        for body in (anchor, HANDED[1][1], anchor, WITHDRAWN, anchor, WITHDRAWN)
    ]


def set_comments(sb, comments):
    st = sb.raw_state()
    st["comments"] = comments
    sb.save(st)


def passed_over_at_exit(r, n):
    """Ticket `n`'s line in the passed-over list that `ended:` closes."""
    (*_, line) = [x for x in r.stdout.splitlines() if x.startswith("passed over: ")]
    assert line.startswith(f"passed over: #{n} "), r.stdout
    assert (
        r.stdout.index("\nended:") > r.stdout.rindex(line) > r.stdout.index("merged:")
    )
    return line


@pytest.mark.parametrize(
    "notes", [after_a_failed_run(2), []], ids=["after-failed-runs", "no-notes"]
)
@pytest.mark.parametrize("local", [True, False], ids=["branch", "branch-on-origin"])
def test_a_ready_slice_with_an_open_pr_is_kept_and_the_run_goes_on(sb, notes, local):
    sb.spec_state(extra={5: {}})
    set_comments(sb, notes)
    push_open_pr(sb, 2)
    sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(2))
    if not local:
        sb.git(sb.repo, "branch", "-D", "implement-2")
    r = sb.drain()
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["5"]
    assert r.stdout.count("kept: #2 implement-2 has an open PR") == 1, r.stdout
    assert "spec: #1 slice #2: implement-2 has an open PR" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[5]]


def test_a_readied_tickets_open_pr_is_landed_after_a_failed_runs_notes(sb):
    sb.write_state({1: {}}, comments=after_a_failed_run(1))
    push_open_pr(sb, 1)
    r = sb.drain("--once")
    assert "landing: #1" in r.stdout, r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]
    assert sb.dispatch_runs() == []


def test_a_readied_tickets_old_build_is_moved_aside_after_a_failed_runs_notes(sb):
    sb.write_state({1: {}}, comments=after_a_failed_run(1))
    add_worktree(sb)
    r = sb.drain("--once")
    assert "implement-1 -> attempt-1-1" in r.stdout, r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def test_a_ticket_drain_never_handed_over_is_not_built_over_its_open_pr(sb):
    sb.write_state({1: {}, 2: {}})
    push_open_pr(sb, 1)
    sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
    r = sb.drain()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "kept: #1 implement-1 has an open PR" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert [m[0] for m in sb.state()["merged"]] == [[2]]
    assert "implement-1 has an open PR" in passed_over_at_exit(r, 1)


def test_an_anchor_with_an_open_pr_stops_the_drain_and_is_not_swapped(sb):
    sb.write_state({1: {}, 2: {}})
    push_open_pr(sb, 1)
    sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
    r = sb.drain("--anchor", "1")
    assert (
        "stopped: --anchor #1 could not be dispatched: implement-1 has an" in r.stdout
    )
    assert sb.dispatch_runs() == []


def test_a_ticket_whose_open_pr_cannot_be_read_is_not_dispatched(sb):
    sb.write_state({1: {}})
    r = sb.drain(env={"FAIL_PR_LIST": "1"})
    assert sb.dispatch_runs() == []
    assert "stopped: every ready ticket's dispatch could not read GitHub" in r.stdout


def test_a_refused_ticket_is_passed_over_once_and_the_rest_of_the_queue_is_worked(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    sb.git(sb.repo, "branch", "implement-1", "origin/main")
    r = sb.drain()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "stopped:" not in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "3"]
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3]]
    assert "passed over: #1 implement-dispatch: branch implement-1 already" in r.stdout
    assert "branch implement-1 already exists" in passed_over_at_exit(r, 1)
    assert sb.labels(1) == ["ready-for-agent"] and sb.handed_comment(1) == []


def test_a_refused_slice_holds_its_spec_and_the_run_goes_on(sb):
    sb.spec_state(extra={5: {}, 6: {}})
    sb.git(sb.repo, "branch", "implement-2", "origin/main")
    r = sb.drain()
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["n"] for c in sb.dispatch_runs()] == ["2", "5", "6"]
    assert [m[0] for m in sb.state()["merged"]] == [[5], [6]]
    assert "spec: #1 slice #2: implement-dispatch: branch implement-2" in r.stdout


def test_a_refused_anchor_stops_the_drain_and_is_not_swapped(sb):
    sb.write_state({1: {}, 2: {}})
    sb.git(sb.repo, "branch", "implement-1", "origin/main")
    r = sb.drain("--anchor", "1")
    assert r.returncode == 1
    assert "stopped: --anchor #1 could not be dispatched: implement-disp" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1"]


def test_a_ticket_another_session_took_before_its_dispatch_is_not_drains_to_resume(
    ctx, monkeypatch, tmp_path
):
    import drain_claims
    import drain_config
    import drain_dispatch
    import drain_errors
    import drain_work
    import tracker_memory

    monkeypatch.setenv("HOME", str(tmp_path))
    ctx.tracker = tracker_memory.MemoryTracker([mem_issue(5, ["in-progress"])])
    ctx.spec, ctx.log_dir = None, str(tmp_path)
    ctx.tracker.comment(5, f"{drain_config.ANCHOR_NOTE} implement-5")

    def taken(*_):
        raise drain_errors.TicketRefused("#5 is labelled in-progress")

    monkeypatch.setattr(drain_dispatch, "dispatch", taken)
    with pytest.raises(drain_errors.TicketRefused):
        drain_work._start_bundle(ctx, 5, "implement-5", [], drain_config.TICKET, [5])
    assert drain_claims.resumable(ctx, set()) == (None, {})
    assert drain.Progress(None).refused == {}
