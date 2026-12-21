"""The branch a clump's PR targets."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from holds import LoopError
from seat_box import origin_default

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd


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
