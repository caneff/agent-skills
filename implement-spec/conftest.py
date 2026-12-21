"""The fixtures the `implement-spec` suites share."""

import frontier_fetch
import pytest


@pytest.fixture(autouse=True)
def no_settle_pause(monkeypatch):
    """No pause between the frontier's two listing reads."""
    monkeypatch.setattr(frontier_fetch, "SETTLE_SECONDS", 0)


@pytest.fixture
def tmp(tmp_path):
    """`tmp_path` as the string the helpers here join paths onto."""
    return str(tmp_path)
