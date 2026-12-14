"""The split check (#2779) of `check-file-size.py`: a change that splits an
over-cap file, judged on throwaway repos built on `check_file_size_test`'s."""

# ruff: noqa: F811
import pytest
from check_file_size_test import CAP, LIST, check, commit, git, repo  # noqa: F401  (a fixture)

PAD = "# pad\n" * (CAP // 6 + 10)
OLD = "def moved():\n    return 1\n\n\ndef _hidden():\n    return 2\n\n\ndef kept():\n    return 3\n"


def based(root, caller="from big import moved\n", extra=None):
    """Commit a base holding the over-cap `big.py` and its callers, and make
    it `origin/main`."""
    (root / "big.py").write_text(OLD + PAD)
    (root / "caller.py").write_text(caller)
    for name, text in (extra or {}).items():
        (root / name).write_text(text)
    (root / LIST).write_text("big.py\n")
    commit(root)
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")


def split(root, piece="def moved():\n    return 1\n", piece_name="piece.py"):
    (root / "big.py").write_text(
        "def _hidden():\n    return 2\n\n\ndef kept():\n    return 3\n"
    )
    (root / piece_name).write_text(piece)
    (root / LIST).write_text("# none\n")
    commit(root)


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


@pytest.mark.parametrize("args", [["--changed", "origin/nope"]])
def test_an_unreadable_base_still_fails_the_check(repo, args):
    based(repo)
    split(repo)
    assert check(repo, *args)[0] == 1
