"""What the performance mechanical-pass suite and recording suite both read."""
# test-only: the performance suites' shared fixtures

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
NOW = 1_000_100


def recorded_durations():
    with (FIX / "durations.json").open(encoding="utf-8") as f:
        return json.load(f)
