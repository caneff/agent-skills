"""`loop.py tail`'s command line: what a merged slice's one call does, in
order, and what it leaves undone when a step is refused."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

import pytest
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
