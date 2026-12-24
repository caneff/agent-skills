"""Fixtures the run suites share; not a suite itself."""
# test-only: the run suites'

import json
import os
import subprocess
import sys
from pathlib import Path

import runfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import contextlib


def _commit_shas():
    """Two distinct commits of this repo: `land` refuses a sha that is no
    commit there (#1979). A one-commit clone has only one, and says so."""
    here = str(Path(__file__).resolve().parent)
    top = runfile.checkout_top(here)
    out = subprocess.run(
        ["git", "-C", top, "rev-list", "--max-count=2", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    if len(out) < 2:
        raise RuntimeError(f"{top} has one commit; these suites need two")
    return out[0], out[1]


SHA_A, SHA_B = _commit_shas()


def reopen_permissions(root):
    """Give every entry under `root` (and `root` itself) owner access again, so
    pytest can remove a tree a test took permissions away from."""
    for dirpath, dirnames, filenames in os.walk(root):
        Path(dirpath).chmod(0o700)
        for name in dirnames + filenames:
            with contextlib.suppress(OSError):
                (Path(dirpath) / name).chmod(0o700)


def drop_repo_field(run_id, root):
    """Rewrite a run file as one written before the `repo` field existed."""
    target = runfile.path(run_id, root)
    with Path(target).open() as fh:
        run = json.load(fh)
    del run["repo"]
    with Path(target).open("w") as fh:
        json.dump(run, fh)


def drop_job(run_id, root, lowest):
    """Rewrite a run file as one written before jobs existed: a clump with no
    `job` key, which reads as no record at all (a fresh registration records
    `none`)."""
    target = runfile.path(run_id, root)
    with Path(target).open() as fh:
        run = json.load(fh)
    matched = [e for e in run["clumps"] if min(e["tickets"]) == lowest]
    if not matched:
        raise KeyError(f"no clump #{lowest} in run {run_id}")
    del matched[0]["job"]
    with Path(target).open("w") as fh:
        json.dump(run, fh)


def make_pane(run_id, root, *lowest):
    """Rewrite the clumps whose lowest ticket is in `lowest` as `pane`: `clump`
    records every worker as a subagent (#3260), so a pane clump exists only as
    a run file written before that."""
    target = runfile.path(run_id, root)
    with Path(target).open() as fh:
        run = json.load(fh)
    for entry in run["clumps"]:
        if min(entry["tickets"]) in lowest:
            entry["kind"] = "pane"
    with Path(target).open("w") as fh:
        json.dump(run, fh)
