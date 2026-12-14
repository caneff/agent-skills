"""The fixture repo both performance suites audit."""

import shutil
from pathlib import Path

import pytest


@pytest.fixture
def repo(tmp_path):
    dest = tmp_path / "repo"
    shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "repo", dest)
    return str(dest)
