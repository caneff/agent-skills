"""Tests for `drain`: a run that defers the PR. The seam and the sandbox:
`drain/drain_sandbox.py`.
"""

from pathlib import Path

import pytest
from drain_sandbox import write
from drain_testlib import defer_seam, deferred_notes


def test_a_red_seam_is_a_failed_build(sb):
    sb.write_state({1: {}})
    sb.set_seam("false")
    sb.drain("--once")
    assert "merged" not in sb.state()
    assert "seam `false` failed" in sb.handed_comment(1)[0]


def test_a_deferred_seam_leaves_the_pr_open_and_the_drain_merges_it_after_the_next_bundle(
    sb,
):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "recording")
    r = sb.drain("--max", "9")
    assert r.returncode == 0, r.stderr
    # #1 is retried after each other bundle: it defers again after #2, and merges after #3.
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3], [1]], r.stdout
    assert [c["n"] for c in sb.dispatch_runs()] == ["1", "2", "3"]
    assert sb.handed_comment(1) == [] and "ready-for-human" not in sb.labels(1)
    assert not [c for c in sb.herdr_calls() if c[:2] == ["agent", "prompt"]]
    assert deferred_notes(sb) == ["deferred: obs: recording"]
    assert (
        "\ndeferred:\n" not in r.stdout
    )  # merged since: the summary lists no deferred PR
    assert sb.ended_lines(r)[:3] == [
        "bundle ended: #1  deferred: obs: streaming",
        f"bundle ended: #2  merged  https://example.test/pull/102  m{sb.state()['merged'][0][1]}",
        "bundle ended: #1  deferred: obs: recording",
    ]


def test_a_drain_left_with_only_a_deferred_pr_ends_naming_it_and_the_next_drain_merges_it(
    sb,
):
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain()
    assert r.returncode == 0, r.stderr
    assert "merged" not in sb.state()
    assert "deferred:\n  #1  https://example.test/pull/101  obs: streaming" in r.stdout
    assert "in-progress" in sb.labels(1) and sb.handed_comment(1) == []
    r = sb.drain()
    assert [m[0] for m in sb.state()["merged"]] == [[1]], r.stdout
    assert len(sb.dispatch_runs()) == 1
    assert deferred_notes(sb) == ["deferred: obs: streaming"]


def test_a_deferral_counts_toward_no_limit_so_the_rest_of_the_queue_is_still_worked(sb):
    sb.write_state({1: {}, 2: {}, 3: {}})
    defer_seam(sb, "streaming", "streaming", "streaming")
    r = sb.drain("--max", "2")
    assert [m[0] for m in sb.state()["merged"]] == [[2], [3]], r.stdout
    assert "ended: --max 2 reached" in r.stdout


def test_a_seam_that_defers_saying_nothing_is_noted_as_such_not_with_drains_own_lines(
    sb,
):
    sb.write_state({1: {}})
    sb.set_seam("test -e work-1.txt && exit 75; true")
    sb.drain("--once")
    assert deferred_notes(sb) == ["deferred: the seam exited 75 with no output"]


@pytest.mark.parametrize("code", [1, 74, 76])
def test_any_other_seam_exit_is_still_a_failed_build_with_no_deferred_note(sb, code):
    sb.write_state({1: {}})
    sb.set_seam(f"echo nope; exit {code}")
    r = sb.drain("--once")
    assert "merged" not in sb.state()
    assert sb.handed_comment(1) and deferred_notes(sb) == []
    assert "deferred" not in r.stdout


def test_a_deferred_note_that_cannot_be_posted_still_defers_and_says_so(sb):
    sb.write_state({1: {}})
    defer_seam(sb, "streaming")
    r = sb.drain("--once", env={"PR_COMMENT_FAIL": "1"})
    assert sb.handed_comment(1) == [] and "merged" not in sb.state()
    [line] = sb.ended_lines(r)
    assert line.startswith(
        "bundle ended: #1  deferred: obs: streaming (note not posted: "
    )
    assert line.endswith("fake gh: pr comment refused)")


def test_the_seam_runs_on_the_pr_merged_into_current_main(sb):
    # The PR is built on the commit before main's tip: `tip` comes from
    # main, `work-1.txt` from the PR, so only the merge holds both.
    sb.write_state({1: {}})
    sb.set_seam("test -e tip && test -e work-1.txt")
    write(Path(sb.repo, "tip"), "t\n")
    sb.git(sb.repo, "add", ".")
    sb.git(sb.repo, "commit", "-qm", "tip")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.drain("--once", env={"RESET_TO_OLD": "1"})
    assert [m[0] for m in sb.state().get("merged", [])] == [[1]]
