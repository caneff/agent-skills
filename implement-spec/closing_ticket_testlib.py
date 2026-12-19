"""What the closing-check suites share: the generator, a repo's seam declaration
and the `body(...)` seam.
"""
# test-only: the closing-ticket suites'

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import closing_ticket as T

GENERATOR = str(Path(__file__).resolve().parent / "closing_ticket.py")

DECLARED = """# Fixture repo

## End-to-end seam

- **Seam**: `npm run test:e2e` over the headless solver bundle
- **Blind to**: the live editor — grid rendering at 4x4 and 6x6
"""


@pytest.fixture
def repo(tmp_path_factory):
    """Make a fixture repo dir holding `agents` as its AGENTS.md (none if None)."""

    def make(agents=DECLARED):
        root = tmp_path_factory.mktemp("fixture")
        if agents is not None:
            (root / "AGENTS.md").write_text(agents)
        return str(root)

    return make


def body(*args, **kwargs):
    """`T.body` with the default branch every case but the refusal names."""
    kwargs.setdefault("default", "main")
    return T.body(*args, **kwargs)


def clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
