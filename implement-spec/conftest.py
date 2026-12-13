"""The fixtures the `implement-spec` suites share."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frontier_fetch


@pytest.fixture(autouse=True)
def no_settle_pause(monkeypatch):
    """No pause between the frontier's two listing reads."""
    monkeypatch.setattr(frontier_fetch, "SETTLE_SECONDS", 0)
