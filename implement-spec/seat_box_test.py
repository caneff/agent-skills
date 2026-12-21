"""The default-branch reader names its fix when the checkout records none."""

import subprocess

import pytest
import seat_box
from holds import LoopError


def test_origin_default_reads_the_repo_it_is_given_and_never_assumes_main(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True)

    git("init", "-q")
    ref = "refs/remotes/origin/HEAD"
    git("symbolic-ref", ref, "refs/remotes/origin/trunk")
    assert seat_box.origin_default(str(tmp_path)) == "origin/trunk"
    git("symbolic-ref", "--delete", ref)
    with pytest.raises(LoopError, match="git remote set-head origin -a"):
        seat_box.origin_default(str(tmp_path))
