"""Tests for `drain`: the hand-over comment says what was tried (#2631). The seam and the
sandbox: `drain/drain_sandbox.py`.
"""

import drain_tries
from drain_testlib import handed


def tried_lines(comment):
    return [x for x in comment.splitlines() if x.startswith("- try ")]


def test_the_comment_lists_each_try_what_it_committed_and_how_it_ended(sb):
    sb.write_state({1: {}})
    sb.set_seam("false")
    sb.drain("--once")
    first, second = tried_lines(handed(sb))
    assert first.startswith("- try 1 (started the worker): 1 commit (`"), first
    assert "build 1`); ended: seam `false` failed" in first, first
    assert second.startswith("- try 2 (prompted with try 1's failure): no new commit; ")
    assert "ended: seam `false` failed" in second, second


def test_the_comment_says_the_idle_worker_was_resumed(sb):
    sb.write_state({1: {}})
    sb.drain("--once", env={"FAIL_TICKETS": "1"})
    (only,) = tried_lines(handed(sb))
    assert "drain also prompted it to continue while idle with no PR" in only, only
    assert "resume prompt did not help" in only, only


def test_the_comment_says_the_failed_checks_were_rerun(sb):
    sb.write_state({1: {}})
    sb.drain(
        "--once",
        env={
            "STATUS": "UNSTABLE",
            "CHECK_CONCLUSION": "FAILURE",
            "RERUN_FAILS": "1",
            "DRAIN_RERUN_WAIT": "0.3",
            "PR_SETTLE_POLL": "0",
        },
    )
    first, second = tried_lines(handed(sb))
    assert "drain also re-ran its failed checks" in first, first
    assert "re-ran" not in second, second


def test_commits_that_cannot_be_read_are_said_not_counted_as_none(sb):
    ctx = type("Ctx", (), {"root": sb.repo, "default": "origin/main"})()
    assert drain_tries.commits(ctx, "no-such-branch", "0" * 40).startswith(
        "commits unread: "
    )


def test_mains_commits_a_worker_merged_in_are_not_listed_as_its_own(sb):
    ctx = type("Ctx", (), {"root": sb.repo, "default": "origin/main"})()
    sb.git(sb.repo, "checkout", "-q", "-b", "implement-1", "origin/main")
    since = drain_tries.head(ctx, "implement-1")
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "mine")
    sb.git(sb.repo, "checkout", "-q", "main")
    sb.git(sb.repo, "commit", "-q", "--allow-empty", "-m", "theirs")
    sb.git(sb.repo, "push", "-q", "origin", "main")
    sb.git(sb.repo, "checkout", "-q", "implement-1")
    sb.git(sb.repo, "merge", "-q", "--no-ff", "-m", "merge main", "origin/main")
    said = drain_tries.commits(ctx, "implement-1", since)
    assert "mine" in said and "merge main" in said and "theirs" not in said, said
