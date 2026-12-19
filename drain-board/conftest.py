"""Shares board_api_test.py's fixture world with the other board suites."""

import pytest
from board_actions_test import herdr  # noqa: F401
from board_api_test import get, world  # noqa: F401


@pytest.fixture(autouse=True)
def own_dismissed_file(tmp_path, monkeypatch):
    """No test reads or writes the real dismissed-cards file."""
    monkeypatch.setenv("DRAIN_BOARD_DISMISSED_FILE", str(tmp_path / "dismissed.json"))
