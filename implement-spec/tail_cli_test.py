"""`loop.py tail`'s command line: what a merged slice's one call does, in
order, and what it leaves undone when a step is refused."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

import pytest
import runfile
from tail_testlib import world  # noqa: F401


def tail(world, sha, *extra, **env):
    return world.loop("tail", "run-t", "--clump", "7", "--sha", sha, *extra, **env)


def test_tail_cleans_up_records_the_landing_and_reports_hub_and_frontier(world):
    sha = world.squash()
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.cleanups() == [
        ["--repo", str(world.repo), "--unlock-agent", "abc", "implement-7"]
    ]
    assert world.entry()["landed"] == sha
    assert got.stdout.splitlines() == [
        "cleanup   done implement-7",
        f"landed    #7 {sha}",
        "hub       re-explore: this landing touched shared.py",
        "frontier  nothing on it for label `ready-for-agent`",
        "frontier  nothing on it for label `ready-for-human`",
    ]


def test_tail_prints_the_frontier_and_a_landing_that_touched_no_hub(world):
    world.candidates([["a.py"], ["b.py"]])
    world.issues = [
        {
            "number": 8,
            "title": "next slice",
            "state": "open",
            "body": "",
            "assignees": [],
            "labels": [{"name": "ready-for-agent"}],
        }
    ]
    got = tail(world, world.squash(), "--no-outstanding")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "hub       none touched" in got.stdout
    assert "unblocked   8 next slice" in got.stdout


def test_tail_with_a_question_owed_cleans_nothing(world):
    got = tail(world, world.squash(), "--outstanding", "may I drop it?")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "may I drop it?" in got.stderr
    assert world.cleanups() == [] and world.entry()["landed"] is None


def test_tail_that_does_not_say_whether_a_question_is_owed_is_refused(world):
    got = tail(world, world.squash())
    assert got.returncode == 2
    assert "--no-outstanding" in got.stderr
    assert world.cleanups() == []


def test_tail_refuses_a_sha_that_is_no_commit_before_cleaning(world):
    got = tail(world, "d" * 40, "--no-outstanding")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert world.cleanups() == [] and world.entry()["landed"] is None


def test_tail_records_nothing_when_cleanup_refuses(world):
    got = tail(world, world.squash(), "--no-outstanding", FAKE_CLEANUP_EXIT="1")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "merge-cleanup exited 1" in got.stderr
    assert world.entry()["landed"] is None


@pytest.mark.parametrize("broken", ["hub", "frontier"])
def test_tail_says_which_read_it_could_not_make_and_fails(world, broken):
    if broken == "hub":
        (world.cache / "run-t" / "candidates.json").unlink()
    else:
        world.issues = None
    sha = world.squash()
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 1, got.stdout
    assert f"{broken:<9} unknown:" in got.stdout
    assert world.entry()["landed"] == sha


def test_tail_run_again_repeats_the_reads_and_cleans_nothing_twice(world):
    sha = world.squash()
    world.issues = None
    first = tail(world, sha, "--no-outstanding")
    assert first.returncode == 1
    assert "Traceback" not in first.stderr, first.stderr
    world.issues = []
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "cleanup   already done" in got.stdout and "hub " in got.stdout
    assert len(world.cleanups()) == 1


def test_tail_refuses_the_prs_head_as_the_merge_sha(world):
    world.squash()
    got = tail(world, world.head, "--no-outstanding")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "not on origin/spec-1" in got.stderr
    assert world.cleanups() == [] and world.entry()["landed"] is None


def cleanup_ran(world, sha):
    """The state a `merge-cleanup` that removed everything and then failed
    leaves (#3034): no workspace, no branch, so no recorded base either."""
    world.git("worktree", "remove", "--force", str(world.workspace))
    world.git("branch", "-q", "-D", "implement-7")
    world.git("push", "-q", "origin", "--delete", "implement-7")
    runfile.pr_up("run-t", 7, 9, root=str(world.cache))
    world.view.update(state="MERGED", mergeCommit={"oid": sha})


def test_tail_run_after_a_cleanup_that_already_ran_records_the_landing(world):
    sha = world.squash()
    cleanup_ran(world, sha)
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "cleanup   already done: implement-7" in got.stdout
    assert world.cleanups() == [] and world.entry()["landed"] == sha


@pytest.mark.parametrize(
    "change, said",
    [
        ({"state": "OPEN"}, "is not merged"),
        ({"mergeCommit": {"oid": "d" * 40}}, "merged at"),
        ({"mergeCommit": None}, "merged at"),
        ({"headRefName": "implement-8"}, "is for implement-8"),
    ],
)
def test_tail_after_cleanup_refuses_a_pr_that_does_not_prove_the_landing(
    world, change, said
):
    sha = world.squash()
    cleanup_ran(world, sha)
    world.view.update(change)
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 1
    assert said in got.stderr and "Traceback" not in got.stderr, got.stderr
    assert world.entry()["landed"] is None


def test_tail_after_cleanup_refuses_while_the_remote_branch_is_left(world):
    sha = world.squash()
    cleanup_ran(world, sha)
    world.git("push", "-q", "origin", f"{world.head}:refs/heads/implement-7")
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "push origin --delete implement-7" in got.stderr, got.stderr
    assert world.entry()["landed"] is None


def test_tail_after_cleanup_with_no_pr_on_record_is_refused(world):
    sha = world.squash()
    world.git("worktree", "remove", "--force", str(world.workspace))
    world.git("branch", "-q", "-D", "implement-7")
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "no PR on record" in got.stderr, got.stderr
    assert world.cleanups() == [] and world.entry()["landed"] is None


def test_tail_after_cleanup_refuses_while_the_ticket_is_still_claimed(world):
    sha = world.squash()
    cleanup_ran(world, sha)
    world.ticket_labels = ["in-progress"]
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "#7 is still claimed" in got.stderr, got.stderr
    assert world.entry()["landed"] is None


def test_tail_does_not_call_cleanup_done_while_the_worktree_is_left(world):
    # everything `cleanup_ran` leaves, but for the worktree
    sha = world.squash()
    world.git("checkout", "-q", "--detach", cwd=world.workspace)
    world.git("branch", "-q", "-D", "implement-7")
    world.git("push", "-q", "origin", "--delete", "implement-7")
    runfile.pr_up("run-t", 7, 9, root=str(world.cache))
    world.view.update(state="MERGED", mergeCommit={"oid": sha})
    got = tail(world, sha, "--no-outstanding")
    assert got.returncode == 1
    assert "Traceback" not in got.stderr, got.stderr
    assert "already done" not in got.stdout, got.stdout
    assert world.entry()["landed"] is None
