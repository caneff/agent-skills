"""The file-size cap (#2430): `check-file-size.py` run on throwaway repos whose
`origin/main` is the base a change is judged against."""

import subprocess

import pytest
from file_size_fixtures import CAP, CHECK, LIST, check, commit, git, make_repo, write
from tracked_scan import GIT_ENV


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


def test_an_unchanged_listed_file_passes(repo):
    assert check(repo)[0] == 0


def test_a_new_file_at_the_cap_passes_and_one_byte_over_fails(repo):
    write(repo, "new.py", CAP)
    commit(repo)
    assert check(repo)[0] == 0
    write(repo, "new.py", CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "new.py: 20481 bytes, a new file over the 20480-byte cap" in out


def test_listing_a_new_file_does_not_excuse_it(repo):
    write(repo, "new.py", CAP + 1)
    (repo / LIST).write_text("big.py\nnew.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "new.py: 20481 bytes, a new file over" in out


def test_a_listed_file_may_not_grow_but_may_shrink(repo):
    write(repo, "big.py", CAP + 101)
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "big.py: grew from 20580 to 20581 bytes" in out
    write(repo, "big.py", CAP + 50)
    commit(repo)
    assert check(repo)[0] == 0


def test_a_file_that_crosses_the_cap_passes_only_when_listed_as_owed(repo):
    write(repo, "small.py", CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "small.py: grew from 100 to 20481 bytes" in out
    (repo / LIST).write_text("big.py\nsmall.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out


def test_a_file_at_the_cap_on_the_base_crosses_it_like_any_other(repo):
    write(repo, "edge.py", CAP)
    commit(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    write(repo, "edge.py", CAP + 1)
    (repo / LIST).write_text("big.py\nedge.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out


def test_the_failure_of_a_crossing_file_names_both_ways_out(repo):
    write(repo, "small.py", CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert f"add the bare path `small.py` to {LIST}" in out
    assert "or split it now" in out
    assert "deep modules" in out
    assert "keep it whole" not in out


def test_a_moved_listed_file_keeps_its_size_as_the_ceiling(repo):
    git(repo, "mv", "big.py", "moved.py")
    (repo / LIST).write_text("moved.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out


def test_an_unlisted_file_already_over_on_the_base_fails(repo):
    (repo / LIST).write_text("")
    commit(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    code, out = check(repo)
    assert code == 1
    assert "big.py: 20580 bytes, over the 20480-byte cap and not listed" in out


@pytest.mark.parametrize("entry", ["small.py", "gone.py"])
def test_an_entry_with_nothing_to_excuse_must_be_removed(repo, entry):
    (repo / LIST).write_text(f"big.py\n{entry}\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert f"{entry}: listed in {LIST} but" in out


@pytest.mark.parametrize(
    "path",
    [
        "pkg/fixtures/data.py",
        "tests/x_golden/brief.md",
        "docs/research/note.md",
        "docs/agents/friction-log.md",
        "vendored/lib.js",
        "package-lock.json",
    ],
)
def test_exempt_files_are_not_capped(repo, path):
    write(repo, path, CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 0, out


@pytest.mark.parametrize(
    "path", ["lockedskill/ref/big.md", "extraskill/SKILL.md", "lockedskill/a/b.py"]
)
def test_a_file_under_a_vendored_skill_directory_is_not_capped(repo, path):
    write(repo, path, CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 0, out


def test_implement_is_capped_even_though_the_lock_file_names_it(repo):
    (repo / ".skill-lock.json").write_text(
        '{"skills": {"implement": {}, "lockedskill": {}}}'
    )
    write(repo, "implement/own.py", CAP + 1)
    write(repo, "lockedskill/theirs.py", CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "implement/own.py: 20481 bytes, a new file over" in out
    assert "lockedskill/theirs.py" not in out


def test_a_file_under_a_directory_no_lock_file_names_is_still_capped(repo):
    write(repo, "ownskill/SKILL.md", CAP + 1)
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "ownskill/SKILL.md" in out


@pytest.mark.parametrize("lock", [".skill-lock.json", ".extra-skills.json"])
@pytest.mark.parametrize("state", ["missing", "unparseable", "wrong-shape"])
def test_a_lock_file_that_cannot_be_read_fails_the_check(repo, lock, state):
    if state == "missing":
        (repo / lock).unlink()
    else:
        (repo / lock).write_text("{nope" if state == "unparseable" else "[]")
    code, out = check(repo)
    assert code == 1
    assert f"cannot judge the file sizes: {lock}" in out


@pytest.mark.parametrize(
    ("path", "head", "recipe"),
    [
        ("x/SKILL.md", "", "references/"),
        ("x/mod.py", "", "deep modules"),
        ("x/lib.rs", "", "thin `main`"),
        ("x/mod_test.py", "", "split by behaviour"),
        ("x/stubs.py", "# test-only: a suite's\n", "split by behaviour"),
        ("x/tests/it.rs", "", "split by behaviour"),
        ("x/run.test.sh", "", "split by behaviour"),
        ("docs/research/probe.py", "", "deep modules"),
        ("x/notes.md", "", "linked file"),
        ("x/driver.mjs", "", "deep modules"),
        ("tests/all.sh", "", "sourced file"),
        ("tests/check-refs.py", "", "deep modules"),
        ("x/tool", "#!/usr/bin/env bash\n", "sourced file"),
    ],
)
def test_the_failure_gives_the_split_recipe_for_the_kind(repo, path, head, recipe):
    write(repo, path, CAP + 1, head)
    commit(repo)
    code, out = check(repo)
    assert code == 1, out
    assert f"{path}: " in out
    assert recipe in out
    assert "keep it whole" in out


def test_the_test_recipe_names_a_helper_module_and_the_skill_recipe_a_condition(repo):
    assert "helper module" in check(repo, "--recipe", "x/mod_test.py")[1]
    assert "not true on every run" in check(repo, "--recipe", "x/SKILL.md")[1]


def test_changed_names_the_base_to_judge_growth_against(repo):
    write(repo, "big.py", CAP + 200)
    commit(repo)
    git(repo, "update-ref", "refs/heads/later", "HEAD")
    assert check(repo, "--changed", "later")[0] == 0
    assert check(repo, "--changed", "origin/main")[0] == 1


def test_growth_the_base_made_since_the_branch_point_is_not_this_change(repo):
    git(repo, "checkout", "-qb", "work")
    git(repo, "checkout", "-q", "main")
    write(repo, "big.py", CAP + 10)
    commit(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "work")
    code, out = check(repo)
    assert code == 0, out


@pytest.mark.parametrize("args", [["--changed", "nowhere"], []])
def test_a_base_that_cannot_be_read_fails_the_check(repo, args):
    git(repo, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
    code, out = check(repo, *args)
    assert code == 1
    assert "cannot" in out


def test_a_missing_exception_list_fails_the_check(repo):
    (repo / LIST).unlink()
    code, out = check(repo)
    assert code == 1
    assert LIST in out


def test_recipe_prints_the_split_recipe_of_a_file_that_is_not_failing(repo):
    code, out = check(repo, "--recipe", "big.py")
    assert code == 0, out
    assert "deep modules" in out


WRAPPER = CHECK.parent / "file-size.test.sh"


def test_the_gate_suite_runs_the_check_against_the_base_it_is_handed(repo):
    write(repo, "big.py", CAP + 200)
    commit(repo)
    git(repo, "update-ref", "refs/heads/later", "HEAD")
    for base, code in (("later", 0), ("origin/main", 1)):
        run = subprocess.run(
            ["bash", str(WRAPPER)],
            cwd=repo,
            env={**GIT_ENV, "TESTS_CHANGED_BASE": base},
            capture_output=True,
            text=True,
        )
        assert run.returncode == code, run.stdout + run.stderr


def test_a_kept_whole_file_may_grow_but_an_owed_one_may_not(repo):
    (repo / LIST).write_text("big.py # one state machine, read top to bottom\n")
    write(repo, "big.py", CAP + 500)
    commit(repo)
    code, out = check(repo)
    assert code == 0, out


def test_a_kept_whole_entry_with_no_over_cap_file_must_be_removed(repo):
    (repo / LIST).write_text("big.py\nsmall.py # reason\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert f"small.py: listed in {LIST} but" in out


def test_a_new_over_cap_file_passes_only_with_a_kept_whole_entry(repo):
    write(repo, "new.py", CAP + 1)
    (repo / LIST).write_text("big.py\nnew.py # the reason\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out
    (repo / LIST).write_text("big.py\nnew.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "new.py: 20481 bytes, a new file over" in out


def test_a_change_that_crosses_the_cap_may_not_keep_the_file_whole(repo):
    write(repo, "small.py", CAP + 1)
    (repo / LIST).write_text("big.py\nsmall.py # reason\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "small.py: grew from 100 to 20481 bytes" in out
    assert "its `# reason` entry does not excuse a change that crosses the cap" in out


def test_an_entry_with_an_empty_reason_fails_by_name(repo):
    (repo / LIST).write_text("big.py #  \n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert (
        "big.py: listed in tests/file-size-exceptions.txt with an empty reason" in out
    )
