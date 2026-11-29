"""The shellcheck gate (#2068), tested through its seam: `bash tests/all.sh`
(and `--changed <base>`) in a scratch repo that holds the gate's files and the
shell under test (`gate_fixture` builds it).

Every red asserts shellcheck's own message or the checker's, never a bare
non-zero exit (defect class 3)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_fixture import bare_project, commit, make_repo, path_without_uv, rev
from gate_fixture import seam as gate_seam

GATE_FILES = ("tests/shellcheck.test.sh", "tests/check-shellcheck.py")
# SC2066: a double-quoted `for` list runs once. An error-severity finding.
PLANTED = 'for f in "$a $b"; do echo "$f"; done\n'
PLANTED_MESSAGE = "SC2066"


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path, GATE_FILES, {"clean.sh": "#!/bin/sh\necho ok\n"})


def seam(repo, *args, env=None):
    return gate_seam(repo, "CHECK_SHELLCHECK_PROJECT", *args, env=env)


def test_a_planted_error_fails_the_seam_with_shellchecks_message(repo):
    (repo / "bad.sh").write_text("#!/bin/bash\n" + PLANTED)
    commit(repo, "plant")
    code, out = seam(repo)
    assert code != 0, out
    assert "FAIL tests/shellcheck.test.sh" in out, out
    assert "bad.sh:2:10: error:" in out and PLANTED_MESSAGE in out, out

    (repo / "bad.sh").write_text("#!/bin/bash\necho ok\n")
    commit(repo, "fix")
    code, out = seam(repo)
    assert code == 0, out
    assert "PASS tests/shellcheck.test.sh" in out, out


def test_a_shebang_script_with_no_sh_suffix_is_checked(repo):
    (repo / "bin").mkdir()
    (repo / "bin" / "tool").write_text("#!/usr/bin/env bash\n" + PLANTED)
    commit(repo, "plant")
    code, out = seam(repo)
    assert code != 0, out
    assert "bin/tool:2:10: error:" in out, out


def test_a_warning_does_not_fail_the_gate(repo):
    # SC2034 (a variable assigned and never used) is warning severity: under
    # `-S warning` this goes red, under the gate's `-S error` it does not.
    (repo / "warn.sh").write_text("#!/bin/bash\nunused=1\n")
    commit(repo, "a warning")
    code, out = seam(repo)
    assert code == 0, out
    assert "PASS tests/shellcheck.test.sh" in out, out


def test_the_environment_cannot_silence_the_gate(repo, tmp_path):
    (repo / "bad.sh").write_text("#!/bin/bash\n" + PLANTED)
    (repo / ".shellcheckrc").write_text(f"disable={PLANTED_MESSAGE}\n")
    commit(repo, "plant, with an rc file disabling it")
    home = tmp_path / "home"
    home.mkdir()
    for rc in (".shellcheckrc", "shellcheckrc"):  # ~ and $XDG_CONFIG_HOME
        (home / rc).write_text(f"disable={PLANTED_MESSAGE}\n")
    code, out = seam(
        repo,
        env={
            "SHELLCHECK_OPTS": f"-e {PLANTED_MESSAGE}",
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home),
        },
    )
    assert code != 0, out
    assert "bad.sh:2:10: error:" in out and PLANTED_MESSAGE in out, out


def test_an_unreadable_tracked_file_fails_the_gate_by_name(repo):
    (repo / "bin").mkdir()
    (repo / "bin" / "tool").symlink_to("nowhere")
    commit(repo, "a tracked symlink to nothing")
    code, out = seam(repo)
    assert code != 0, out
    assert (
        "check-shellcheck: cannot read bin/tool to tell whether it is shell" in out
    ), out


def test_an_excluded_directory_is_not_checked(repo):
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "vendored.sh").write_text("#!/bin/bash\n" + PLANTED)
    commit(repo, "vendored")
    code, out = seam(repo)
    assert code == 0, out


def test_the_seam_fails_when_the_project_pins_no_shellcheck(repo, tmp_path):
    bare = bare_project(tmp_path, "no-shellcheck")
    code, out = seam(repo, env={"CHECK_SHELLCHECK_PROJECT": str(bare)})
    assert code != 0, out
    assert "FAIL tests/shellcheck.test.sh" in out, out
    assert (
        f"check-shellcheck: shellcheck did not run: {bare}'s locked environment "
        "has no shellcheck"
    ) in out, out


def test_the_seam_fails_when_uv_is_not_on_path(repo, tmp_path):
    code, out = seam(repo, env={"PATH": path_without_uv(tmp_path)})
    assert code != 0, out
    assert "FAIL tests/shellcheck.test.sh" in out, out
    assert "check-shellcheck: uv is not on PATH, so shellcheck did not run" in out, out


@pytest.fixture
def old_error(repo):
    """An error already on the base, so only a run that checks it goes red."""
    (repo / "old.sh").write_text("#!/bin/bash\n" + PLANTED)
    (repo / "uv.lock").write_text("version = 1\n")
    commit(repo, "an error already on the base")
    return rev(repo)


def test_a_narrowed_run_checks_the_changed_files_only(repo, old_error):
    (repo / "new.sh").write_text("#!/bin/bash\necho ok\n")
    commit(repo, "a clean change")
    code, out = seam(repo, "--changed", old_error)
    assert code == 0, out
    assert "PASS tests/shellcheck.test.sh" in out, out

    (repo / "new.sh").write_text("#!/bin/bash\n" + PLANTED)
    commit(repo, "an error in the change")
    code, out = seam(repo, "--changed", old_error)
    assert code != 0, out
    assert "new.sh:2:10: error:" in out, out
    assert "old.sh" not in out, out


def test_a_change_to_the_lockfile_checks_the_whole_repo(repo, old_error):
    (repo / "uv.lock").write_text("version = 2\n")
    commit(repo, "change the lockfile")
    code, out = seam(repo, "--changed", old_error)
    assert code != 0, out
    assert "check-shellcheck: uv.lock changed: checking the whole repo" in out, out
    assert "old.sh:2:10: error:" in out, out


def test_a_full_run_ignores_an_inherited_base(repo, old_error):
    (repo / "new.sh").write_text("#!/bin/bash\necho ok\n")
    commit(repo, "a clean change")
    code, out = seam(repo, env={"TESTS_CHANGED_BASE": old_error})
    assert code != 0, out
    assert "old.sh:2:10: error:" in out, out
