"""Setup the split closure suites share; not a suite itself.

Every case is a fixture repo written under pytest's `tmp_path`: a declaration
in `AGENTS.md` and a few files that include each other. Nothing here runs a
generator, because nothing in the resolver may.
"""
# test-only: the closure suites'

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_fixtures import reopen_permissions

CLOSURE = str(Path(__file__).resolve().parent / "closure.py")

DECLARED = """# Fixture repo

## Include closure

- **Directive**: `#include <path>`
- **Generator**: `make examples`
"""


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, env=env
    )


@pytest.fixture(autouse=True)
def restore_permissions(tmp_path_factory):
    """Some tests take a directory's or a file's read permission away; open
    every entry back up at teardown so pytest can remove the tree."""
    yield
    reopen_permissions(tmp_path_factory.getbasetemp())


@pytest.fixture
def repo(tmp_path_factory):
    """Factory: a fixture repo on disk, `{path: text}` plus an `AGENTS.md`, or
    no `AGENTS.md` at all when `agents` is None. Returns its root as a str."""

    def make(files, agents=DECLARED):
        root = str(tmp_path_factory.mktemp("repo"))
        git(root, "init", "-q")
        if agents is not None:
            files = {**files, "AGENTS.md": agents}
        for path, text in files.items():
            full = str(Path(root, path))
            Path(full).parent.mkdir(parents=True, exist_ok=True)
            with Path(full).open("w") as fh:
                fh.write(text)
        return root

    return make


SHARED = {
    "examples/_shared/line-kind.js": "// the shared snippet\n",
    "examples/skyscraper/component.js": "#include ../_shared/line-kind.js\n",
    "examples/thermo/component.js": "#include ../_shared/line-kind.js\n",
    "examples/outside/component.js": "#include ../skyscraper/component.js\n",
    "docs/notes.md": "no include here\n",
}


def candidate(number, *files):
    return {"number": number, "files": list(files)}
