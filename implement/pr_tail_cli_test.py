"""`pr_tail.py`'s command line (#2866): one verdict per step, in order, and
what a failed step leaves undone."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

from pathlib import Path

import pytest
from one_call_testlib import sh, world  # noqa: F401

SCRIPT = Path(__file__).resolve().parent / "pr_tail.py"
BODY = "Closes #7\n\nDoor: two-way: nothing\n"


def tail(world, *extra, body=BODY):
    path = world.tmp / "body.md"
    if body is not None:
        path.write_text(body)
    args = ["--title", "t", "--ticket", "7", "--body-file", str(path)]
    return world.run(SCRIPT, *args, *extra)


def verdicts(got):
    return [ln.split()[0] for ln in got.stdout.splitlines() if ln[:1].isalpha()]


def test_every_step_prints_a_pass_and_the_pr_is_created_from_the_body(world):
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    steps = ["preflight", "stale", "gate", "push", "pr", "settle", "closes", "cleanup"]
    assert verdicts(got) == steps
    assert "FAIL" not in got.stdout
    assert world.remote_has("work")
    create = world.gh_calls("pr", "create")[0]
    assert create[create.index("--body-file") + 1] == str(world.tmp / "body.md")
    assert "--base" not in create
    assert f"head={world.head}" in got.stdout
    assert "blocker: live-session mine" in got.stdout
    assert world.log.read_text().strip() == f"--repo {world.repo} work --dry-run"


def test_an_open_pr_is_reused_and_its_body_rewritten(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "main"}]
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    assert world.gh_calls("pr", "create") == []
    assert world.gh_calls("pr", "edit")[0][2] == "9"


def test_a_slice_opens_into_its_base_and_has_no_closing_check(world):
    world.push(f"{world.head}~1:refs/heads/spec-1")
    sh(world.repo, "git", "fetch", "-q", "origin", env=world.ssh)
    sh(world.repo, "git", "config", "branch.work.base", "spec-1")
    world.gh["view"]["baseRefName"] = "spec-1"
    world.gh["view"]["closingIssuesReferences"] = []
    got = tail(world)
    assert got.returncode == 0, got.stdout + got.stderr
    create = world.gh_calls("pr", "create")[0]
    assert create[create.index("--base") + 1] == "spec-1"
    assert "closes    n/a" in got.stdout


def test_a_failed_gate_pushes_nothing_and_names_the_steps_left(world):
    (world.repo / "stray.txt").write_text("x")
    got = tail(world)
    assert got.returncode == 1
    assert "gate      FAIL:" in got.stdout and "stray.txt" in got.stdout
    assert "not run: push, pr, settle, closes, cleanup" in got.stdout
    assert world.gh_calls("pr", "create") == []
    assert not world.remote_has("work")


def test_a_stale_reference_stops_unless_it_is_acknowledged(world):
    world.commit("old_tool.py", "y = 2\n")
    world.commit("notes.md", "run old_tool.py\n")
    world.push("HEAD:main")
    sh(world.repo, "git", "mv", "old_tool.py", "new_tool.py")
    sh(world.repo, "git", "commit", "-qm", "rename")
    world.gh["head"] = sh(world.repo, "git", "rev-parse", "HEAD")
    got = tail(world)
    assert got.returncode == 1 and "stale     FAIL:" in got.stdout, got.stdout
    assert "notes.md:1" in got.stdout
    assert not world.remote_has("work")
    got = tail(world, "--stale-ok")
    assert got.returncode == 0, got.stdout + got.stderr
    assert "notes.md:1" in got.stdout


@pytest.mark.parametrize("body", [None, "no closing line\n", "`Closes #7`\n"])
def test_a_body_that_closes_nothing_is_refused_before_the_push(world, body):
    got = tail(world, body=body)
    assert got.returncode == 1 and "preflight  FAIL:" in got.stdout, got.stdout
    assert "body" in got.stdout and "not run: stale, gate" in got.stdout
    assert world.gh_calls("pr", "create") == []
    assert not world.remote_has("work")


def test_a_repo_that_is_not_the_users_is_not_pushed_to(world):
    world.gh["login"] = "someone-else"
    got = tail(world)
    assert got.returncode == 1 and "refusing to push" in got.stdout, got.stdout
    assert not world.remote_has("work")


def test_the_default_branch_is_not_pushed(world):
    sh(world.repo, "git", "checkout", "-q", "main")
    got = tail(world)
    assert got.returncode == 1 and "no work branch" in got.stdout, got.stdout


def test_a_failed_check_fails_settle_and_stops(world):
    world.gh["view"]["statusCheckRollup"][0]["conclusion"] = "FAILURE"
    world.gh["view"]["mergeStateStatus"] = "UNSTABLE"
    got = tail(world)
    assert got.returncode == 1 and "settle    FAIL:" in got.stdout, got.stdout
    assert "not run: closes, cleanup" in got.stdout


def test_checks_still_running_exit_3(world):
    world.gh["view"]["statusCheckRollup"][0]["status"] = "IN_PROGRESS"
    world.gh["view"]["mergeStateStatus"] = "UNSTABLE"
    got = tail(world, "--checks-seconds", "0.01")
    assert got.returncode == 3, got.stdout + got.stderr


def test_a_pr_that_closes_nothing_fails_the_closing_step(world):
    world.gh["view"]["closingIssuesReferences"] = []
    got = tail(world)
    assert got.returncode == 1 and "closes    FAIL:" in got.stdout, got.stdout
    assert "#7" in got.stdout and "not run: cleanup" in got.stdout


def test_a_dry_run_that_reached_no_blocker_line_is_not_none(world):
    (world.bindir / "merge-cleanup").write_text("#!/bin/sh\nexit 1\n")
    got = tail(world)
    assert got.returncode == 1 and "cleanup   FAIL:" in got.stdout, got.stdout
    assert "unknown" in got.stdout


def test_a_reference_to_another_repos_issue_does_not_close_ours(world):
    ref = {"number": 7, "repository": {"name": "other", "owner": {"login": "o"}}}
    world.gh["view"]["closingIssuesReferences"] = [ref]
    got = tail(world)
    assert got.returncode == 1 and "closes    FAIL:" in got.stdout, got.stdout


def test_a_push_url_naming_another_repo_is_refused(world):
    url = "ssh://git@github.com/someone/r.git"
    sh(world.repo, "git", "remote", "set-url", "--push", "origin", url)
    got = tail(world)
    assert got.returncode == 1 and "origin pushes to" in got.stdout, got.stdout
    assert not world.remote_has("work")


def test_an_open_pr_into_another_base_is_not_reused(world):
    world.gh["open_prs"] = [{"number": 9, "url": "u9", "baseRefName": "spec-1"}]
    got = tail(world)
    assert got.returncode == 1 and "pr        FAIL:" in got.stdout, got.stdout
    assert world.gh_calls("pr", "edit") == []
