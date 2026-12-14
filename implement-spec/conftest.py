"""The fixtures the `implement-spec` suites share."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier_fetch
from closing_ticket_testlib import DECLARED


@pytest.fixture(autouse=True)
def no_settle_pause(monkeypatch):
    """No pause between the frontier's two listing reads."""
    monkeypatch.setattr(frontier_fetch, "SETTLE_SECONDS", 0)


@pytest.fixture
def tmp(tmp_path):
    """`tmp_path` as the string the helpers here join paths onto."""
    return str(tmp_path)


@pytest.fixture
def empty_live(tmp_path):
    """`dispatch` demands its in-flight snapshot; an explicit empty list is how
    a test says no worker is live."""
    path = tmp_path / "empty-live.json"
    path.write_text("[]")
    return str(path)


@pytest.fixture
def repo(tmp_path_factory):
    """Make a fixture repo dir holding `agents` as its AGENTS.md (none if None)."""

    def make(agents=DECLARED):
        root = tmp_path_factory.mktemp("fixture")
        if agents is not None:
            (root / "AGENTS.md").write_text(agents)
        return str(root)

    return make
