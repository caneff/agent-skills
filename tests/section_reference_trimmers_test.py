import importlib.util
import re
from pathlib import Path

import pytest


@pytest.fixture
def checker():
    spec = importlib.util.spec_from_file_location(
        "checker", Path(__file__).with_name("check-section-references.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "prose",
    [
        "See § Alpha and § Beta",  # cross-reference conjunction
        "See § Alpha and `x`",  # trailing conjunction
        "See § Alpha's rule",  # possessive
        "See § Alpha. Then more",  # sentence punctuation
    ],
)
def test_each_trimmer_cuts_the_prose_to_the_heading_name(checker, prose):
    match = re.search(checker.SECTION, prose)
    assert checker.reference_targets(match) == [("Alpha", [])]


def test_a_trimmer_added_to_prose_trimmers_runs(checker, monkeypatch):
    monkeypatch.setattr(
        checker,
        "PROSE_TRIMMERS",
        (*checker.PROSE_TRIMMERS, ("footnote", lambda v: v.split(" [^", 1)[0])),
    )
    match = re.search(checker.SECTION, "See § Alpha [^1] for details")
    assert ("Alpha", []) in checker.reference_targets(match)


def test_step_locator_is_read_before_punctuation_cuts_the_label(checker):
    match = re.search(checker.SECTION, "See § Before the PR: step 5 for details.")
    assert ("Before the PR", [5]) in checker.reference_targets(match)
