"""Tests for sm_link: inspect, decode and encode a SudokuMaker link on sudoku-kit.

The codec itself (sudoku_kit) is not installed in this repo's test env, so the
tests inject a fake codec; what is under test is this file's own report and
file handling.
"""

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import sm_link


class FakeCodec:
    """Stands in for sudoku_kit.link_codec: links are `fake:<json>`."""

    def read_puzzle(self, source):
        if source.startswith("bad"):
            raise ValueError("not a SudokuMaker link or payload")
        return json.loads(source.removeprefix("fake:"))

    def encode_link(self, doc):
        return "fake:" + json.dumps(doc)


def link(doc):
    return "fake:" + json.dumps(doc)


def board(size, cells=None, constraints=()):
    return {
        "puzzle": {
            "width": size,
            "height": size,
            "cells": cells if cells is not None else [{}] * (size * size),
            "constraints": list(constraints),
        }
    }


def test_inspect_reports_every_field():
    cells = [{}] * 81
    cells[0] = {"given": True, "value": 5}  # corner: ring and given
    cells[40] = {"value": 3}  # centre: entered
    doc = board(9, cells, [{"type": 1}, {"type": 301}, {"type": 301}])
    line = sm_link.inspect_document(doc)
    assert line == (
        "9x9 · 81 cells · 1 given · ring: 1/32 · entered: 1 · types {1,301}"
    )


def test_missing_width_and_height_default_to_nine():
    doc = {"puzzle": {"cells": [{}] * 81, "constraints": []}}
    assert sm_link.inspect_document(doc).startswith("9x9 · 81 cells · 0 givens")


def test_size_from_width_when_present():
    assert sm_link.inspect_document(board(11)).startswith("11x11 · 121 cells")


def test_ring_dropped_when_cells_do_not_square_up():
    doc = board(9, [{}] * 10)
    assert "ring:" not in sm_link.inspect_document(doc)


def test_main_inspect_batch_reports_a_bad_link_and_goes_on():
    out, err = io.StringIO(), io.StringIO()
    good = link(board(9))
    code = sm_link.main(
        ["inspect", "bad1", good], io.StringIO(), out, err, codec=FakeCodec()
    )
    assert code == 1
    assert out.getvalue().count("\n") == 1
    assert "9x9" in out.getvalue()
    assert "bad1" in err.getvalue()


def test_main_inspect_reads_links_from_stdin():
    out, err = io.StringIO(), io.StringIO()
    stdin = io.StringIO(link(board(9)) + "\n\n" + link(board(6)) + "\n")
    code = sm_link.main(["inspect"], stdin, out, err, codec=FakeCodec())
    assert code == 0
    assert [ln[:3] for ln in out.getvalue().splitlines()] == ["9x9", "6x6"]


def test_inspect_with_no_links_is_a_usage_error():
    err = io.StringIO()
    code = sm_link.main(
        ["inspect"], io.StringIO(""), io.StringIO(), err, codec=FakeCodec()
    )
    assert code == 2
    assert "usage" in err.getvalue()


def test_decode_then_encode_round_trips_the_document(tmp_path):
    doc = board(9)
    dest = tmp_path / "board.json"
    out, err = io.StringIO(), io.StringIO()
    assert (
        sm_link.main(
            ["decode", link(doc), str(dest)], io.StringIO(), out, err, codec=FakeCodec()
        )
        == 0
    )
    assert json.loads(dest.read_text()) == doc
    linkfile = tmp_path / "link.txt"
    assert (
        sm_link.main(
            ["encode", str(dest), str(linkfile)],
            io.StringIO(),
            out,
            err,
            codec=FakeCodec(),
        )
        == 0
    )
    assert linkfile.read_text() == link(doc) + "\n"


def test_decode_writes_to_stdout_for_dash():
    out = io.StringIO()
    code = sm_link.main(
        ["decode", link(board(9)), "-"],
        io.StringIO(),
        out,
        io.StringIO(),
        codec=FakeCodec(),
    )
    assert code == 0
    assert json.loads(out.getvalue())["puzzle"]["width"] == 9


def test_encode_reads_stdin_for_dash():
    out = io.StringIO()
    stdin = io.StringIO(json.dumps(board(9)))
    code = sm_link.main(
        ["encode", "-", "-"], stdin, out, io.StringIO(), codec=FakeCodec()
    )
    assert code == 0
    assert out.getvalue() == link(board(9)) + "\n"


def test_decode_failure_exits_one_and_writes_nothing(tmp_path):
    dest = tmp_path / "board.json"
    err = io.StringIO()
    code = sm_link.main(
        ["decode", "bad", str(dest)],
        io.StringIO(),
        io.StringIO(),
        err,
        codec=FakeCodec(),
    )
    assert code == 1
    assert "error:" in err.getvalue()
    assert not dest.exists()


def test_unknown_command_is_a_usage_error():
    err = io.StringIO()
    code = sm_link.main(["frob"], io.StringIO(), io.StringIO(), err, codec=FakeCodec())
    assert code == 2
    assert "usage" in err.getvalue()


def run(argv, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    code = sm_link.main(argv, io.StringIO(stdin), out, err, codec=FakeCodec())
    return code, out.getvalue(), err.getvalue()


def test_unknown_command_with_arguments_is_a_usage_error():
    code, out, err = run(["frob", "a", "b"])
    assert (code, out) == (2, "")
    assert "usage" in err


def test_decode_with_one_argument_is_a_usage_error():
    code, out, err = run(["decode", link(board(9))])
    assert (code, out) == (2, "")
    assert "usage" in err


def test_decode_reads_the_link_from_stdin_for_dash():
    code, out, _ = run(["decode", "-", "-"], stdin=link(board(9)) + "\n")
    assert code == 0
    assert json.loads(out) == board(9)


def test_inspect_types_sort_numerically():
    doc = board(9, constraints=[{"type": 1000}, {"type": 301}, {"type": 2}])
    assert sm_link.inspect_document(doc).endswith("types {2,301,1000}")


def test_malformed_documents_are_refused_not_defaulted():
    for puzzle in (
        {"cells": [{}] * 81, "width": "11"},
        {"cells": [{}] * 81, "width": True},
        {"width": 9},
        {"cells": [{}] * 81, "constraints": 5},
        {"cells": [{}] * 81, "constraints": [{"type": [1]}]},
        {"cells": [{}] * 81, "constraints": [7]},
    ):
        try:
            sm_link.inspect_document({"puzzle": puzzle})
        except ValueError:
            continue
        raise AssertionError(f"accepted {puzzle}")


def test_a_malformed_document_does_not_stop_the_batch():
    bad = link({"puzzle": {"cells": [{}] * 81, "constraints": 5}})
    code, out, err = run(["inspect", bad, link(board(6))])
    assert code == 1
    assert out.startswith("6x6")
    assert "error:" in err
