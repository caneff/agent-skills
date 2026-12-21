"""The default-branch reader whose failure is a `LoopError`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import shellcmd
from holds import LoopError


def origin_default(repo="."):
    """`origin/<default>`, as the checkout at `repo` records it — never
    assumed to be `main`."""
    try:
        return shellcmd.default_branch(repo)
    except shellcmd.CmdError as exc:
        raise LoopError(str(exc)) from None
