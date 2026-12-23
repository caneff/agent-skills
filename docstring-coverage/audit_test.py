"""Tests for docstring-coverage's parser."""

import json

from audit import parse_findings


def test_d103_hit_is_a_document_row():
    ruff_json = json.dumps(
        [
            {
                "filename": "sample.py",
                "location": {"row": 9},
                "code": "D103",
                "message": "Missing docstring in public function",
            }
        ]
    )
    rows = parse_findings(ruff_json)
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["bucket"], row["file"], row["line"], row["category"]) == (
        "document",
        "sample.py",
        9,
        "missing-function-docstring",
    )
    assert "extra" not in row
    assert row["summary"] == "missing function docstring at sample.py:9"
    assert row["failure"] == ""


def test_no_ruff_hits_is_no_rows():
    assert parse_findings(json.dumps([])) == []
