"""`loop.py pr-check`'s command line: one verdict per check, and an exit status
that reads a check that could not run as no pass."""

# ruff: noqa: F811 (a test takes the imported `world` fixture by name)

from tail_testlib import commit, sh, world  # noqa: F401


def check(world, *extra):
    return world.loop("pr-check", "run-t", "--clump", "7", "--pr", "9", *extra)


def verdicts(out):
    return {ln.split()[0]: ln.split()[1] for ln in out.splitlines()}


def test_pr_check_passes_a_clean_slice_and_owes_a_rerun_with_no_seam_section(world):
    got = check(world, "--seam-run-at", world.head)
    said = verdicts(got.stdout)
    assert (said["pr"], said["gate"], said["fix-check"]) == ("pass",) * 3, got.stdout
    assert said["ancestry"] == "yes"
    # no AGENTS.md on the base: the seam section cannot be compared
    assert said["seam"] == "rerun"
    assert got.returncode == 0, got.stdout


SECTION = "## End-to-end seam\n\n- **Seam**: `true`\n"
CI = SECTION + "- **CI**: runs the seam on PRs into spec-<p>\n"


def with_section(world, section):
    """`section` on the base and merged into the slice's head."""
    sh(world.repo, "git", "checkout", "-q", "-B", "spec-1", "origin/spec-1")
    commit(world.repo, "AGENTS.md", section)
    world.git("push", "-q", "origin", "spec-1")
    sh(world.repo, "git", "checkout", "-q", "main")
    world.git("fetch", "-q", "origin", cwd=world.workspace)
    sh(world.workspace, "git", "merge", "-q", "--no-edit", "origin/spec-1")
    world.git("push", "-q", "origin", "implement-7", cwd=world.workspace)
    world.head = sh(world.workspace, "git", "rev-parse", "HEAD")
    world.view["headRefOid"] = world.head


def test_pr_check_skips_the_rerun_when_the_seam_section_is_the_same(world):
    with_section(world, SECTION)
    got = check(world, "--seam-run-at", world.head)
    assert verdicts(got.stdout)["seam"] == "skip", got.stdout


def test_pr_check_owes_a_rerun_when_the_base_moved_past_the_run_at_the_head(world):
    with_section(world, SECTION)
    world.squash()
    got = check(world, "--seam-run-at", world.head)
    said = verdicts(got.stdout)
    assert (said["ancestry"], said["seam"]) == ("no", "rerun"), got.stdout


def test_pr_check_takes_the_ci_path_only_when_the_head_has_a_check(world):
    with_section(world, CI)
    assert verdicts(check(world).stdout)["seam"] == "ci"
    world.view["statusCheckRollup"] = []
    assert verdicts(check(world).stdout)["seam"] == "rerun"


def test_pr_check_will_not_retarget_a_slice_whose_base_went_unrecorded(world):
    sh(world.repo, "git", "config", "--unset", "branch.implement-7.base")
    got = check(world)
    assert got.returncode == 2
    assert "not recorded" in got.stderr and "gh pr edit" not in got.stdout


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


def test_pr_check_that_cannot_read_the_pr_exits_2_not_a_failed_check(world):
    world.view = None
    got = check(world)
    assert got.returncode == 2
    assert "gh pr view 9 failed" in got.stderr
