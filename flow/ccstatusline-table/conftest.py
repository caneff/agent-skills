"""Fixtures the `table-statusline.py` suites share. `isolated_git` is not
autouse, so this directory's other suites do not get it."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "implement"))
from gemini_usage_fixtures import (
    install_agy,
    write_agy_token,
)
from table_statusline_support import (
    git,
    scrub_git_env,
)


@pytest.fixture
def isolated_git(tmp_path, monkeypatch):
    scrub_git_env(monkeypatch, tmp_path)


@pytest.fixture
def repo(tmp_path, isolated_git):
    r = tmp_path / "proj"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "f.txt").write_text("a\nb\n")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def env(tmp_path, isolated_git):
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
