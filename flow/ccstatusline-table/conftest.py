"""Fixtures the `table-statusline.py` suites share. `isolated_git` is asked for
by name, so the other suite here does not get it."""

import os
import sys
from pathlib import Path

import pytest
from table_statusline_support import git

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "implement"))
from gemini_usage_fixtures import install_agy, write_agy_token


@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    """No live gitconfig or exported GIT_* reaches a test's git
    (CODING_STANDARDS.md rule 2)."""
    for k in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "proj"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "f.txt").write_text("a\nb\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def env(tmp_path):
    """Temp HOME and an `agy` that fails, so no helper reaches the network."""
    stub = tmp_path / "bin"
    stub.mkdir()
    install_agy(stub)
    home = tmp_path / "home"
    home.mkdir()
    write_agy_token(home)  # signed in: `Gem ?` then means only "no fresh reading"
    return {
        "HOME": str(home),
        "PATH": f"{stub}:{os.environ['PATH']}",
        "GIT_CONFIG_GLOBAL": os.environ["GIT_CONFIG_GLOBAL"],
        "GIT_CONFIG_NOSYSTEM": "1",
    }
