"""`closing_ticket.py`'s command line refusing a default branch it cannot read."""
# ruff: noqa: F811  (`repo` is a fixture imported from closing_ticket_testlib)

import subprocess
import sys
from pathlib import Path

from closing_ticket_testlib import GENERATOR, clean_env, repo  # noqa: F401


def test_the_cli_refuses_when_the_default_branch_cannot_be_read(repo):
    # A fixture under a TMPDIR inside some checkout must still read as no
    # repo: the ceiling stops git's discovery at the fixture's parent.
    root = repo()
    env = clean_env()
    env["GIT_CEILING_DIRECTORIES"] = str(Path(root).parent)
    out = subprocess.run(
        [sys.executable, GENERATOR, root, "366", "--no-surface"],
        capture_output=True,
        text=True,
        env=env,
    )
    assert out.returncode == 1, out.stdout
    assert "Traceback" not in out.stderr, out.stderr
    assert "--default" in out.stderr, out.stderr
