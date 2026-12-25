import frontier_fetch
import pytest


@pytest.fixture(autouse=True)
def no_settle_pause(monkeypatch):
    monkeypatch.setattr(frontier_fetch, "SETTLE_SECONDS", 0)


@pytest.fixture
def tmp(tmp_path):
    return str(tmp_path)
