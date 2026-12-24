"""Tests for `drain`: a ready ticket whose branch has an open PR is not dispatched whatever its
notes say, and a dispatch refusal passes one ticket over, not the run (#3210). The seam and
the sandbox: `drain/drain_sandbox.py`.
"""

import pytest
from drain_testlib import mem_issue
from drain_work_handoff_test import HANDED, add_worktree, push_open_pr

WITHDRAWN = "drain anchor withdrawn: its dispatch claimed nothing"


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


@pytest.mark.parametrize("workspace", [True, False])
def test_a_ticket_drain_never_handed_over_is_not_built_over_its_open_pr(sb, workspace):
    sb.write_state({1: {}, 2: {}})
    push_open_pr(sb, 1)
    if not workspace:
        sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
    r = sb.drain()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "kept: #1 implement-1 has an open PR" in r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]
    assert [m[0] for m in sb.state()["merged"]] == [[2]]
    why = "workspace kept" if workspace else "implement-1 has an open PR"
    assert why in passed_over_at_exit(r, 1)


@pytest.mark.parametrize("env", [{}, {"FAIL_PR_LIST": "implement-2"}])
def test_a_ticket_with_an_open_pr_is_not_built_in_another_tickets_bundle(sb, env):
    sb.write_state({1: {}, 2: {}, 3: {}})
    push_open_pr(sb, 2)
    sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(2))
    r = sb.drain("--once", env={"TAKE": "2 3", **env})
    assert [c["tickets"] for c in sb.dispatch_runs()] == [["1", "3"]], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1, 3]]
    assert sb.labels(2) == ["ready-for-agent"]


def test_a_refusal_about_a_bundled_ticket_starts_the_anchor_alone(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain(env={"TAKE": "3", "REFUSE_TICKETS": "3"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["tickets"] for c in sb.dispatch_runs()] == [
        ["1", "3"],
        ["1"],
        ["2", "3"],
        ["2"],
        ["3"],
    ]
    assert [m[0] for m in sb.state()["merged"]] == [[1], [2]], r.stdout
    assert "bundle started: #1 ticket 1  host" in r.stdout, "#3 is not in the bundle"
    assert "#3 is labelled needs-info" in passed_over_at_exit(r, 3)


def test_a_deferred_landings_tickets_are_not_built_while_its_pr_waits(sb):
    sb.write_state(
        {1: {}, 2: {}, 3: {}},
        comments=[*HANDED[:1], ["1", "drain bundle: 1 2 (of 2 candidates)"], HANDED[1]],
    )
    push_open_pr(sb, 1)
    sb.git(sb.repo, "worktree", "remove", "--force", sb.worktree(1))
    st = sb.raw_state()
    st["prs"]["implement-1"]["closes"] = [1, 2]
    sb.save(st)
    sb.set_seam("test -e work-3.txt || { echo busy; exit 75; }")
    r = sb.drain()
    assert [c["n"] for c in sb.dispatch_runs()] == ["3"], r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[3]]
    assert "kept: #1" not in r.stdout, "deferred, not kept"


def test_a_refused_spec_is_passed_over_and_the_run_goes_on(sb):
    sb.spec_state(extra={5: {}})
    r = sb.drain(env={"BRANCH_REFUSE": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert [m[0] for m in sb.state()["merged"]] == [[5]]
    assert "specs:\n  #1  not started: implement-dispatch: #1 has no sub" in r.stdout


def test_a_refused_spec_already_in_progress_is_asked_for_once(sb):
    sb.spec_state(extra={5: {}})
    sb.drain("--anchor", "1", "--once")
    r = sb.drain(env={"BRANCH_REFUSE": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("passed over: #1 implement-dispatch: #1 has no") == 1
    assert [m[0] for m in sb.state()["merged"]] == [[5]]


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
    assert (
        "stopped: GitHub could not be read for any ready ticket: #1 implement-1's"
        in r.stdout
    )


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
