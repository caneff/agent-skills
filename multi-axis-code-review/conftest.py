"""Fixtures this directory's suites share. None is autouse, so a suite gets only
what it asks for."""

from pathlib import Path

import pytest
from review_ledger_support import Env


@pytest.fixture
def home(tmp_path, monkeypatch):
    """The review cache is under HOME: no render writes the real one."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path / "home" / ".cache" / "agent-reviews"


@pytest.fixture
def wt(tmp_path):
    path = tmp_path / "wt"
    (path / "docs" / "agents").mkdir(parents=True)
    (path / "CODING_STANDARDS.md").write_text("x\n")
    return str(path)


@pytest.fixture
def diff(tmp_path):
    path = tmp_path / "diff.patch"
    path.write_text("diff --git a/f b/f\n" * 7)
    return str(path)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def shared_sidecar_fixture():
    return (
        Path(__file__).resolve().parents[1]
        / "implement"
        / "fixtures"
        / "dispositions-sidecar.jsonl"
    )
