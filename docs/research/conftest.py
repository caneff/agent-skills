from pathlib import Path

import pytest
from review_ledger_appender import Appender
from review_ledger_support import Env


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def ap(tmp_path):
    return Appender(tmp_path)


@pytest.fixture
def shared_sidecar_fixture():
    return (
        Path(__file__).resolve().parents[2]
        / "implement"
        / "fixtures"
        / "dispositions-sidecar.jsonl"
    )
