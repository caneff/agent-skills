"""Tests for the staleness cache's pure decision."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import staleness


@pytest.mark.parametrize(
    "audit, record, state, run, reason",
    [
        ({}, None, {"dirty": False, "changed_files": []}, True, "no cached run"),
        (
            {},
            {"age_days": 0},
            {"dirty": True, "changed_files": []},
            True,
            "dirty working tree",
        ),
        (
            {"ground_truth": ["skills/"]},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["skills/a.md"]},
            True,
            "ground-truth change: skills/a.md",
        ),
        (
            {"ground_truth": ["GLOSSARY.md"]},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["GLOSSARY.md"]},
            True,
            "ground-truth change: GLOSSARY.md",
        ),
        (
            {"ground_truth": ["skills"]},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["skillset/a.md"]},
            False,
            "unchanged: 1 files < threshold 10, clean, within backstop",
        ),
        (
            {"backstop_days": 7},
            {"age_days": 7.5},
            {"dirty": False, "changed_files": []},
            True,
            "last run older than backstop (7.5d > 7d)",
        ),
        (
            {"backstop_days": 7},
            {"age_days": 7},
            {"dirty": False, "changed_files": []},
            False,
            "unchanged: 0 files < threshold 10, clean, within backstop",
        ),
        (
            {},
            {"age_days": staleness.DEFAULT_BACKSTOP_DAYS + 1},
            {"dirty": False, "changed_files": []},
            True,
            f"last run older than backstop ({staleness.DEFAULT_BACKSTOP_DAYS + 1}d > {staleness.DEFAULT_BACKSTOP_DAYS}d)",
        ),
        (
            {"threshold": 2},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["a", "b"]},
            True,
            "2 files changed >= threshold 2",
        ),
        (
            {"threshold": 3},
            {"age_days": 0},
            {"dirty": False, "changed_files": ["a", "b"]},
            False,
            "unchanged: 2 files < threshold 3, clean, within backstop",
        ),
        (
            {},
            {"age_days": 0},
            {
                "dirty": False,
                "changed_files": [str(i) for i in range(staleness.DEFAULT_THRESHOLD)],
            },
            True,
            f"{staleness.DEFAULT_THRESHOLD} files changed >= threshold {staleness.DEFAULT_THRESHOLD}",
        ),
    ],
)
def test_should_run(audit, record, state, run, reason):
    """#1729: the staleness rule, in its order: no record, a dirty tree, a
    ground-truth path (a prefix only at a `/`), the backstop, the threshold."""
    assert staleness.should_run(audit, record, state) == (run, reason)
