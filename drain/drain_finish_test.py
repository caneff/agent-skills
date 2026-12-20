"""Tests for `drain`: what a closed or handed-over bundle is recorded as. The seam and the
sandbox: `drain/drain_sandbox.py`.

(Also: Tests for `drain`: a spec run that fails. The seam and the sandbox:)
"""

import os
from pathlib import Path

import drain_errors
import drain_finish
import drain_merge
import drain_shell
import pytest
from drain_sandbox import read


def test_a_failed_bundle_hands_every_claimed_ticket_to_chris_in_one_line(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    r = sb.drain("--once", env={"TAKE": "2", "DRAFT_TICKETS": "1"})
    st = sb.state()
    for n in (1, 2):
        assert "ready-for-human" in sb.labels(n)
        assert "in-progress" not in sb.labels(n)
        assert st["issues"][str(n)]["assignees"] == []
        assert "still a draft" in sb.handed_comment(n)[0]
        assert "\n" not in sb.handed_comment(n)[0].split("\n\nWhat was tried:")[0]
    assert sb.labels(3) == ["ready-for-agent"]
    assert "handed to Chris:\n  #1 #2  " in r.stdout


def test_a_ticket_failing_twice_is_handed_over_and_the_loop_moves_on(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--max", "2", env={"FAIL_TICKETS": "1"})
    assert r.returncode == 0, r.stderr
    assert "ready-for-human" in sb.labels(1)
    assert [m[0] for m in sb.state()["merged"]] == [[2]]
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2"]
    assert any(c[:3] == ["agent", "prompt", "repo-host"] for c in sb.prompts())


def test_a_merge_cleanup_failure_is_a_note_not_a_rebuild(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"CLEANUP_FAIL": "1"})
    assert r.returncode == 0, r.stderr
    assert len(sb.dispatch_runs()) == 1
    assert "merge-cleanup failed: cleanup exploded" in r.stdout
    assert [m[0] for m in sb.state()["merged"]] == [[1]]


def cleanup_log_of(sb, n):
    return Path(sb.tmp, "logs", f"me__repo-implement-{n}-cleanup.log")


@pytest.mark.parametrize(
    "env", [{}, {"LIGHT": "1", "MOOT": "1"}], ids=["merged", "closed"]
)
def test_a_cleanup_failure_is_in_the_progress_lines_before_the_summary_2917(sb, env):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"CLEANUP_FAIL": "1", **env})
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    [ended] = [i for i, x in enumerate(lines) if x.startswith("bundle ended: #1")]
    assert lines[ended + 1] == (
        "note: #1  merge-cleanup failed: cleanup exploded "
        f"(full output: {cleanup_log_of(sb, 1)})"
    )
    summary = "\n".join(lines[ended + 2 :])
    assert "merge-cleanup failed: cleanup exploded" in summary


def test_cleanups_whole_output_is_kept_in_a_log_named_for_the_branch_2917(sb):
    sb.write_state({1: {}})
    log = cleanup_log_of(sb, 1)
    log.parent.mkdir(parents=True)
    log.write_text("an earlier drain's run\n")
    sb.drain("--once", env={"CLEANUP_FAIL": "1"})
    text = log.read_text()
    assert text.startswith("an earlier drain's run\n")
    assert "blockers: a live session" in text
    assert "cleanup exploded" in text
    assert "exit 1" in text


def test_a_clean_cleanup_writes_no_note_line_2917(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once")
    assert "bundle ended: #1  merged" in r.stdout
    assert not [x for x in r.stdout.splitlines() if x.startswith("note:")]
    assert "exit 0" in cleanup_log_of(sb, 1).read_text()


def test_a_cleanup_log_that_cannot_be_written_is_said_and_keeps_the_failure_2917(
    sb, ctx, monkeypatch
):
    ctx.log_dir = str(Path(sb.tmp, "no-such-dir"))
    ctx.root = sb.repo
    monkeypatch.setattr(drain_merge, "worker_done", lambda ctx, branch, pr: ([], []))
    monkeypatch.setenv("PATH", sb.bin, prepend=os.pathsep)
    monkeypatch.setenv("CLEANUP_LOG", sb.cleanup_log)
    monkeypatch.setenv("CLEANUP_FAIL", "1")
    [failed, unlogged] = drain_merge.cleanup_notes(ctx, "implement-1")
    assert failed == "merge-cleanup failed: cleanup exploded"
    assert unlogged.startswith("merge-cleanup's output was not logged: ")


def test_a_plain_bundle_handed_to_chris_closes_no_pane_for_its_subagent_worker(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    assert not [c for c in sb.herdr_calls() if c[:2] == ["pane", "close"]]
    assert "subagent of the repo's host session" in sb.handed_comment(1)[0]


def test_a_ticket_whose_workspace_is_kept_is_not_picked_and_an_anchor_naming_it_is_refused(
    sb,
):
    sb.write_state({1: {}, 2: {}})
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
    r = sb.drain("--anchor", "1")
    assert r.returncode == 1
    assert (
        "--anchor #1 is not an open, ready, unblocked ticket without a kept workspace"
        in r.stdout
    )
    assert sb.dispatch_runs() == []
    sb.drain("--once")
    assert [c["n"] for c in sb.dispatch_runs()] == ["2"]


def test_a_ticket_closed_by_hand_is_moot_with_no_sha_and_never_landed(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "MOOT": "1"})
    assert r.returncode == 0, r.stderr
    assert "closed, no PR:\n  #1  moot (closed, no PR)\n" in r.stdout
    assert "landed" not in r.stdout
    assert "merged:" not in r.stdout
    assert "nothing to drain" not in r.stdout
    assert "implement-1" in read(sb.cleanup_log)


def test_a_landed_ticket_is_recorded_with_the_commit_that_closed_it_not_mains_tip(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "LATER": "1"})
    assert r.returncode == 0, r.stderr
    closing = sb.state()["issues"]["1"]["closed_by"]
    tip = sb.git(sb.origin, "rev-parse", "main")
    assert closing != tip
    assert f"  #1  (landed on main, no PR)  {closing}\n" in r.stdout + "\n"
    assert tip not in r.stdout


def test_a_bundle_of_one_landed_and_one_moot_ticket_records_each_as_what_it_was(sb):
    sb.write_state({1: {}, 2: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "MOOT": "2", "TAKE": "2"})
    assert r.returncode == 0, r.stderr
    closing = sb.state()["issues"]["1"]["closed_by"]
    assert f"merged:\n  #1  (landed on main, no PR)  {closing}" in r.stdout
    assert "closed, no PR:\n  #2  moot (closed, no PR)" in r.stdout


def test_a_close_whose_cause_cannot_be_read_is_not_called_landed_or_moot(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "FAIL_EVENTS": "1"})
    assert r.returncode == 0, r.stderr
    assert "landing not verified" in r.stdout
    assert "(landed on main" not in r.stdout
    assert "moot" not in r.stdout


def test_a_ticket_closed_by_hand_whose_commit_on_main_says_closes_is_landed_not_moot(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "HAND": "1"})
    assert r.returncode == 0, r.stderr
    tip = sb.git(sb.origin, "rev-parse", "main")
    assert f"merged:\n  #1  (landed on main, no PR)  {tip}" in r.stdout
    assert "moot" not in r.stdout


def test_a_closing_commit_that_is_not_on_main_is_not_called_landed(sb):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "OFF_MAIN": "1"})
    assert r.returncode == 0, r.stderr
    assert "landing not verified: closing commit" in r.stdout
    assert "is not on origin/main" in r.stdout
    assert "(landed on main" not in r.stdout


def test_a_closing_commit_git_cannot_find_says_it_could_not_be_checked_not_that_it_is_off_main(
    sb,
):
    sb.write_state({1: {}})
    r = sb.drain("--once", env={"LIGHT": "1", "BOGUS": "1"})
    assert r.returncode == 0, r.stderr
    assert "landing not verified: could not check closing commit" in r.stdout
    assert "is not on origin/main" not in r.stdout


def test_a_landing_not_verified_after_a_failed_fetch_is_never_recorded_as_moot_2303(
    d, ctx, monkeypatch
):
    ctx.default = "origin/main"
    monkeypatch.setattr(drain_merge, "cleanup_notes", lambda ctx, branch: [])

    def git(args, cwd=None, **kw):
        raise drain_errors.DrainError("no route to origin")

    monkeypatch.setattr(drain_shell, "git", git)
    monkeypatch.setattr(drain_finish, "closing_commit", lambda ctx, n: None)
    monkeypatch.setattr(drain_finish, "closes_commit", lambda ctx, n: None)
    [result] = drain_finish.finish_closed(ctx, "implement-1", [1])
    assert result["outcome"] == drain_finish.UNVERIFIED
    assert "landing not verified" in result["via"] and "fetch" in result["via"]
    monkeypatch.setattr(drain_shell, "git", lambda args, cwd=None, **kw: "")
    [result] = drain_finish.finish_closed(ctx, "implement-1", [1])
    assert result["outcome"] == drain_finish.CLOSED, (
        "with a good fetch an absent commit is moot"
    )


def test_a_spec_run_that_fails_hands_the_spec_and_its_claimed_slices_over(
    sb,
):
    # Ticket 8 is another run's claim; 9's parent line names another repo, so its parent cannot be read.
    sb.spec_state(
        extra={
            8: {"labels": ["in-progress"]},
            9: {"labels": ["in-progress"], "body": "Part of other/repo#12\n"},
        }
    )
    sb.drain("--once", env={"SPEC_SLICES": "2 3", "FAIL_TICKETS": "1"})
    for n in (8, 9):
        assert sb.labels(n) == ["in-progress"], "not this spec's: left alone"
        assert ["agent", "get", f"repo-{n}"] not in sb.herdr_calls()
    for n in (1, 2, 3):
        assert "ready-for-human" in sb.labels(n)
        assert "in-progress" not in sb.labels(n)
        assert len(sb.handed_comment(n)) == 1
    assert "The worktree spec-1 is kept" in sb.handed_comment(1)[0]
    assert not [c for c in sb.herdr_calls() if c[:2] == ["pane", "close"]]


def test_a_one_slice_spec_whose_run_lands_it_without_an_integration_pr_is_reported_landed(
    sb,
):
    sb.spec_state(slices=(2,))
    r = sb.drain("--once", env={"SPEC_SLICES": "2", "LIGHT": "1"})
    assert r.returncode == 0, r.stderr
    assert "#1  (landed on main, no PR)" in r.stdout
    assert "spec-1" in read(sb.cleanup_log)
