"""Tests for `visual.py`: the parts of the visual check that read text and name files."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent))
import visual


def test_what_changed_is_the_pr_sections_text_not_the_start_of_the_body():
    body = "Closes #1\n\n## Summary\nunrelated\n\n## What changed\nMoved the card.\nAnd the badge.\n\n## Tests run\nnone\n"
    assert visual.what_changed(body) == "Moved the card. And the badge."


def test_a_bold_what_changed_heading_is_read_too():
    assert (
        visual.what_changed("Intro\n**What changed**\nOne line.\n**Tests run**\nx")
        == "One line."
    )


def test_a_body_with_no_what_changed_falls_back_to_its_start_and_none_says_so():
    assert visual.what_changed("just prose") == "just prose"
    assert visual.what_changed(None) == "(no PR body)"


def test_the_worse_of_two_answers_for_one_pair_wins():
    pairs = [visual.Pair("a.png", "b", "h")]
    got = visual.verdicts(
        pairs, "verdict a.png: pass\nverdict a.png: unsure: blank\nverdict a.png: pass"
    )
    assert got["a.png"] == visual.Verdict(visual.UNSURE, "blank")


def test_an_unanswered_unreadable_or_unrelated_line_is_unsure_never_a_pass():
    pairs = [visual.Pair("a.png", "b", "h"), visual.Pair("b.png", "b", "h")]
    got = visual.verdicts(pairs, "verdict b.png: looks fine\nverdict zzz.png: pass")
    assert got["a.png"].kind == got["b.png"].kind == visual.UNSURE


def test_a_long_reason_is_cut():
    got = visual.read_verdict("regression: " + "x" * 900)
    assert got.kind == visual.REGRESSION and len(got.why) == visual.WHY_CHARS


def test_pairs_name_every_image_either_side_holds(tmp_path):
    for side, names in (
        ("base", ["a.png", "only-base.png"]),
        ("head", ["a.png", "only-head.PNG"]),
    ):
        (tmp_path / side).mkdir(parents=True)
        for n in names:
            (tmp_path / side / n).write_text("x")
        (tmp_path / side / "notes.txt").write_text("not an image")
    pairs = visual.pair_up(str(tmp_path / "base"), str(tmp_path / "head"))
    assert [(p.name, bool(p.base), bool(p.head)) for p in pairs] == [
        ("a.png", True, True),
        ("only-base.png", True, False),
        ("only-head.PNG", False, True),
    ]
