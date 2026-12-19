"""What `tail` and `pr-check` read about one clump: its run-file entry, the
run's target repo, that repo's GitHub slug and the branch the clump's PR
targets."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import runfile
from holds import LoopError
from run_records import clump_entry
from seat_box import git, origin_default

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd


def run_clump(run_id, lowest, root=None):
    """`(entry, repo)` for one clump of one run."""
    try:
        run = runfile.load(run_id, root)
        return clump_entry(run, lowest), runfile.target_repo(run)
    except runfile.RunFileError as exc:
        raise LoopError(str(exc)) from exc


def fetch(repo):
    git(["-C", repo, "fetch", "--quiet", "origin"], timeout=120)


def slug(repo):
    """`owner/name` of `repo`'s origin."""
    try:
        name = shellcmd.origin_slug(repo)
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
    if name is None:
        raise LoopError(f"origin of {repo} is not a github.com remote")
    return name


def recorded_base(repo, branch):
    """The branch `git config branch.<branch>.base` records, else the default
    branch: dispatch records one for a slice alone."""
    try:
        said = shellcmd.git(
            ["-C", repo, "config", f"branch.{branch}.base"], ok=(0, 1)
        ).stdout.strip()
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
    return said or origin_default(repo).split("/", 1)[-1]
