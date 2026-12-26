import json
import sys
import types

import extract_puzzle
import pytest

SHORT = (
    "Normal sudoku rules apply.\n\nHit Counts: short clue.\n\nHit Lines: short clue."
)
LONG = "\n\n".join(f"Rule {i}: " + "word " * 60 for i in range(5))


@pytest.mark.parametrize("rules,expected", [(SHORT, "two"), (LONG, "one")])
def test_layout_hint(rules, expected):
    assert extract_puzzle.layout_hint(rules) == expected


def _run_main(monkeypatch, capsys, puzzle, arg="https://sudokupad.app/abc"):
    """`main` against a fake codec: `puzzle` is what `codec.load` returns, or an
    exception to raise."""
    seen = {}

    def load(src):
        seen["src"] = src
        if isinstance(puzzle, Exception):
            raise puzzle
        return puzzle

    monkeypatch.setitem(
        sys.modules,
        "sudokupad_render",
        types.SimpleNamespace(codec=types.SimpleNamespace(load=load)),
    )
    monkeypatch.setattr(sys, "argv", ["extract_puzzle.py", arg])
    extract_puzzle.main()
    return json.loads(capsys.readouterr().out), seen


def test_main_prints_fields_and_layout(monkeypatch, capsys):
    puzzle = {"metadata": {"title": "T", "author": "A", "rules": SHORT, "solution": ""}}
    out, seen = _run_main(monkeypatch, capsys, puzzle)
    assert seen["src"] == "https://sudokupad.app/abc"
    assert out == {
        "title": "T",
        "author": "A",
        "rules": SHORT,
        "dropped_rules": [],
        "solution": None,
        "layout": "two",
    }


def test_main_keeps_the_title_when_a_longer_key_ends_in_t(monkeypatch, capsys):
    """The old string slice took `t:'` out of `text:'` and printed the wrong title."""
    puzzle = {"metadata": {"title": "right", "rules": SHORT, "text": "wrong"}}
    out, _ = _run_main(monkeypatch, capsys, puzzle)
    assert out["title"] == "right"


def test_main_reads_an_older_blob_whose_fields_sit_at_the_top_level(
    monkeypatch, capsys
):
    """What the real codec returns for `{t:'T',author:'A',rules:..,solution:'123'}`
    (checked offline against sudokupad-render): no `metadata` key."""
    puzzle = {"title": "T", "author": "A", "rules": SHORT, "solution": "123"}
    out, _ = _run_main(monkeypatch, capsys, puzzle)
    assert (out["title"], out["author"], out["solution"]) == ("T", "A", "123")


def test_main_prints_the_solution_the_puzzle_carries(monkeypatch, capsys):
    puzzle = {"metadata": {"title": "T", "rules": SHORT, "solution": "123456789"}}
    out, _ = _run_main(monkeypatch, capsys, puzzle)
    assert out["solution"] == "123456789"


def test_main_exits_when_the_codec_cannot_read_the_puzzle(monkeypatch, capsys):
    with pytest.raises(SystemExit, match="could not read the puzzle: bad blob"):
        _run_main(monkeypatch, capsys, ValueError("bad blob"))


def test_main_exits_when_no_rules(monkeypatch, capsys):
    with pytest.raises(SystemExit, match="no rules"):
        _run_main(monkeypatch, capsys, {"metadata": {"title": "T"}})


def test_main_usage(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["extract_puzzle.py"])
    with pytest.raises(SystemExit, match="usage"):
        extract_puzzle.main()


CHECKING = "Solution checking: the puzzle will check your solution and turn the grid green when it is right."


def test_main_leaves_solution_checking_paragraphs_out_and_lists_them(
    monkeypatch, capsys
):
    puzzle = {
        "metadata": {"title": "T", "author": "A", "rules": f"{SHORT}\n\n{CHECKING}"}
    }
    out, _ = _run_main(monkeypatch, capsys, puzzle)
    assert out["rules"] == SHORT
    assert out["dropped_rules"] == [CHECKING]


@pytest.mark.parametrize(
    "para",
    [
        "Hit Counts: the number of cells a digit checks along its row.",
        "Thermometers: digits increase from the bulb.",
        "Check marks: a digit in a circle is the answer to a clue.",
    ],
)
def test_split_rules_keeps_a_rule_that_only_mentions_the_word(para):
    assert extract_puzzle.split_rules(para) == (para, [])


@pytest.mark.parametrize(
    "para",
    [
        "Solution checker: this puzzle has a solution checker.",
        "Unique solution, checked by the software.",
        "The grid turns green when it is solved.",  # only the green rule matches this
    ],
)
def test_split_rules_drops_other_wordings_of_solution_checking(para):
    assert extract_puzzle.split_rules(f"{SHORT}\n\n{para}") == (SHORT, [para])


def test_split_rules_splits_on_crlf_blank_lines():
    kept, dropped = extract_puzzle.split_rules(f"{SHORT}\r\n\r\n{CHECKING}")
    assert (kept, dropped) == (SHORT, [CHECKING])


def test_main_exits_when_every_paragraph_is_about_checking(monkeypatch, capsys):
    puzzle = {"metadata": {"title": "T", "rules": CHECKING}}
    with pytest.raises(SystemExit, match="nothing left"):
        _run_main(monkeypatch, capsys, puzzle)
