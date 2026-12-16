"""`loop.py pr-check`'s command line: one verdict per check, and an exit status
that reads a check that could not run as no pass."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

from tail_testlib import commit, sh, world  # noqa: F401


def check(world, *extra):
    return world.loop("pr-check", "run-t", "--clump", "7", "--pr", "9", *extra)


def verdicts(out):
    return {ln.split()[0]: ln.split()[1] for ln in out.splitlines()}


def test_pr_check_passes_a_clean_slice_and_says_it_may_skip_the_rerun(world):
    got = check(world, "--seam-run-at", world.head)
    said = verdicts(got.stdout)
    assert (said["pr"], said["gate"], said["fix-check"]) == ("pass",) * 3, got.stdout
    assert said["ancestry"] == "yes"
    # no AGENTS.md on the base: the seam section cannot be compared
    assert said["seam"] == "rerun"
    assert got.returncode == 0, got.stdout


def test_pr_check_skips_the_rerun_when_the_seam_section_is_the_same(world):
    section = "## End-to-end seam\n\n- **Seam**: `true`\n"
    sh(world.repo, "git", "checkout", "-q", "-B", "spec-1", "origin/spec-1")
    commit(world.repo, "AGENTS.md", section)
    world.git("push", "-q", "origin", "spec-1")
    sh(world.repo, "git", "checkout", "-q", "main")
    world.git("fetch", "-q", "origin", cwd=world.workspace)
    sh(world.workspace, "git", "merge", "-q", "--no-edit", "origin/spec-1")
    world.git("push", "-q", "origin", "implement-7", cwd=world.workspace)
    world.head = sh(world.workspace, "git", "rev-parse", "HEAD")
    world.view["headRefOid"] = world.head
    got = check(world, "--seam-run-at", world.head)
    assert verdicts(got.stdout)["seam"] == "skip", got.stdout


def test_pr_check_owes_a_rerun_when_the_base_moved_or_no_run_is_named(world):
    world.squash()
    got = check(world)
    said = verdicts(got.stdout)
    assert said["ancestry"] == "no" and said["seam"] == "rerun", got.stdout
    assert "--seam-run-at" in got.stdout


def test_pr_check_fails_a_dirty_workspace(world):
    (world.workspace / "stray.txt").write_text("x")
    got = check(world)
    assert verdicts(got.stdout)["gate"] == "fail", got.stdout
    assert "stray.txt" in got.stdout
    assert got.returncode == 1


def test_pr_check_fails_a_pr_on_the_wrong_base(world):
    world.view["baseRefName"] = "main"
    world.open_prs = [{"number": 9, "baseRefName": "main"}]
    got = check(world)
    said = verdicts(got.stdout)
    assert said["pr"] == "fail" and said["fix-check"] == "fail", got.stdout
    assert "--base spec-1" in got.stdout
    assert got.returncode == 1


def test_pr_check_fails_a_draft(world):
    world.view["isDraft"] = True
    got = check(world)
    assert verdicts(got.stdout)["pr"] == "fail", got.stdout
    assert got.returncode == 1


def test_pr_check_with_no_workspace_is_unknown_not_a_pass(world):
    sh(world.repo, "git", "worktree", "remove", "--force", str(world.workspace))
    got = check(world)
    assert verdicts(got.stdout)["gate"] == "unknown", got.stdout
    assert got.returncode == 2


def test_pr_check_refuses_when_the_pr_cannot_be_read(world):
    world.view = None
    got = check(world)
    assert got.returncode == 1
    assert "gh pr view 9 failed" in got.stderr
