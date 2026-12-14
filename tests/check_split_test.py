"""The split check (#2779) of `check-file-size.py`: a change that splits an
over-cap file, judged on throwaway repos from `file_size_fixtures`."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from file_size_fixtures import (
    CAP,
    LIST,
    OLD,
    PAD,
    based,
    check,
    commit,
    git,
    make_repo,
    split,
)


@pytest.fixture
def repo(tmp_path):
    return make_repo(tmp_path)


def test_a_caller_left_on_the_old_path_is_named_with_all_four_parts(repo):
    based(repo)
    split(repo)
    code, out = check(repo)
    assert code == 1
    assert (
        "caller.py: still imports moved from big.py, which now lives in piece.py" in out
    )


def test_a_test_file_importing_the_old_path_is_a_caller(repo):
    based(repo, caller="", extra={"big_test.py": "import big\nbig.moved()\n"})
    split(repo)
    code, out = check(repo)
    assert code == 1
    assert "big_test.py: still imports moved from big.py" in out


def test_a_split_whose_callers_import_from_the_pieces_passes(repo):
    based(repo)
    split(repo)
    (repo / "caller.py").write_text("from piece import moved\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0, out
    assert "judged the split of big.py into piece.py: 0 refusal(s)" in out


def test_a_private_name_imported_across_pieces_names_both_files(repo):
    based(repo, caller="")
    split(
        repo, piece="from big import _hidden\n\n\ndef moved():\n    return _hidden()\n"
    )
    code, out = check(repo)
    assert code == 1
    assert "piece.py: imports the private name _hidden from big.py" in out


def test_a_change_that_splits_nothing_is_not_judged(repo):
    based(repo)
    (repo / "extra.py").write_text("from big import nothing\n")
    (repo / "big.py").write_text(OLD + PAD)  # unchanged size, still over the cap
    commit(repo)
    code, out = check(repo)
    assert code == 0 and "split" not in out


def test_shrinking_a_file_without_adding_one_is_not_a_split(repo):
    based(repo)
    (repo / "big.py").write_text("def kept():\n    return 3\n")
    (repo / LIST).write_text("# none\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0 and "split" not in out


def test_a_split_in_a_language_it_does_not_read_is_not_judged_and_passes(repo):
    based(repo)
    (repo / "big.py").unlink()
    (repo / "big.sh").write_text("#!/bin/sh\n" + "# pad\n" * (CAP // 6 + 10))
    commit(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "big.sh").write_text("#!/bin/sh\n")
    (repo / "part.sh").write_text("#!/bin/sh\n")
    (repo / LIST).write_text("# none\n")
    commit(repo)
    code, out = check(repo)
    assert "the split of big.sh was not judged" in out and "only Python" in out
    assert code == 0, out


def test_an_unreadable_base_still_fails_the_check(repo):
    based(repo)
    split(repo)
    assert check(repo, "--changed", "origin/nope")[0] == 1


def test_a_file_still_over_the_cap_is_not_a_split(repo):
    based(repo)
    (repo / "big.py").write_text(OLD.replace("def moved():\n    return 1\n", "") + PAD)
    (repo / "piece.py").write_text("def moved():\n    return 1\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0 and "split" not in out, out


def test_a_file_added_outside_the_old_files_directory_is_no_piece(repo):
    (repo / "pkg").mkdir()
    based(repo)
    (repo / "pkg/big.py").write_text(OLD + PAD)
    (repo / "big.py").unlink()
    (repo / LIST).write_text("pkg/big.py\n")
    commit(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "pkg/big.py").write_text("def kept():\n    return 3\n")
    (repo / "other.py").write_text("def moved():\n    return 1\n")
    (repo / LIST).write_text("# none\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0 and "split" not in out, out


def test_pieces_in_a_subdirectory_are_judged(repo):
    based(repo)
    (repo / "big.py").write_text("def _hidden():\n    return 2\n")
    (repo / "big").mkdir()
    (repo / "big/moved.py").write_text("def moved():\n    return 1\n")
    (repo / LIST).write_text("# none\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert (
        "caller.py: still imports moved from big.py, which now lives in big/moved.py"
        in out
    )


def test_a_non_python_file_added_beside_a_python_split_does_not_unjudge_it(repo):
    based(repo)
    split(repo)
    (repo / "notes.md").write_text("# Notes\n\n- moved: lives in piece.py\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert "caller.py: still imports moved from big.py" in out


def test_a_caller_that_cannot_be_parsed_is_named_not_skipped(repo):
    based(repo, caller="from big import moved\ndef (:\n")
    split(repo)
    code, out = check(repo)
    assert code == 0
    assert "not read as callers, since they could not be parsed: caller.py" in out


def test_a_removed_entry_on_a_file_still_over_the_cap_is_judged_as_a_split(repo):
    based(repo)
    (repo / "big.py").write_text(OLD.replace("def moved():\n    return 1\n", "") + PAD)
    (repo / "piece.py").write_text("def moved():\n    return 1\n")
    (repo / LIST).write_text("# none\n")
    commit(repo)
    code, out = check(repo)
    assert code == 1
    assert (
        "caller.py: still imports moved from big.py, which now lives in piece.py" in out
    )


def test_a_relative_import_of_the_repo_root_is_read_not_raised(repo):
    based(repo, caller="from . import moved\n")
    split(repo)
    code, out = check(repo)
    assert code == 0 and "Traceback" not in out, out
    assert "judged the split of big.py into piece.py: 0 refusal(s)" in out
