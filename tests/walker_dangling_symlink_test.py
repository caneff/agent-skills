"""Every audit file walker returns only regular files (#2615). A dangling
symlink that reaches a reader ends the audit with no rows (#2584)."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "all-audits" / "harness"))
sys.path.insert(0, str(ROOT / "ci-downloads"))
import audit
import auditlib
import gatefiles

# One real file and one dangling link per shape a walker picks up.
REAL = ("tests/real.sh", "pkg/real.py", ".github/workflows/real.yml")
DANGLING = ("tests/old.sh", "pkg/old.py", ".github/workflows/old.yml")

WALKERS = {
    "gatefiles.walk": (
        lambda root: [p.relative_to(root).as_posix() for p in gatefiles.walk(root)],
        ["tests/real.sh"],
    ),
    "audit._files": (
        lambda root: [p.relative_to(root).as_posix() for p in audit._files(root)],
        [".github/workflows/real.yml", "tests/real.sh"],
    ),
    "auditlib.walk_source": (
        lambda root: auditlib.walk_source(str(root), (".py", ".sh", ".yml")),
        [".github/workflows/real.yml", "pkg/real.py", "tests/real.sh"],
    ),
}


@pytest.mark.parametrize("name", WALKERS)
def test_walker_returns_only_regular_files(tmp_path, name):
    for rel in (*REAL, *DANGLING):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    for rel in REAL:
        (tmp_path / rel).write_text("")
    for rel in DANGLING:
        # The target sits beside the link: `audit._files` resolves a path to
        # decide it is a workflow, so a target elsewhere would hide the link.
        (tmp_path / rel).symlink_to("gone")

    walk, expected = WALKERS[name]

    assert sorted(walk(tmp_path)) == expected
