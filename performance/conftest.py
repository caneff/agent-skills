"""The fixture repo both performance suites audit."""

import shutil

import pytest
from performance_audit_test_support import FIX


@pytest.fixture
def repo(tmp_path):
    dest = tmp_path / "repo"
    shutil.copytree(FIX / "repo", dest)
    return str(dest)
