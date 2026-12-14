"""The `sb` fixture every backstop command-line suite takes."""

import pytest
from backstop_sandbox import Sandbox


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)
