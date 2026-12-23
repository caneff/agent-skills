"""Tests for duplication's jscpd parser."""

import json

from audit import main, parse_jscpd, parse_jscpd_json


def test_one_duplicate_pair_is_one_consolidate_row():
    sample = json.dumps(
        {
            "duplicates": [
                {
                    "firstFile": {"name": "a.py", "start": 4, "end": 19},
                    "secondFile": {"name": "b.py", "start": 6, "end": 21},
                    "format": "python",
                    "fragment": "...",
                    "lines": 16,
                    "tokens": 92,
                }
            ]
        }
    )
    rows = parse_jscpd(sample)
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["file"], row["line"], row["category"], row["bucket"]) == (
        "a.py",
        4,
        "token-clone",
        "consolidate",
    )
    assert row["extra"]["clone_tokens"] == 92
    assert "b.py:6" in row["summary"]
    assert row["failure"] == ""
    assert row["owner"] == "b.py:6"


def test_no_duplicates_is_no_rows():
    assert parse_jscpd(json.dumps({"duplicates": []})) == []


def _dup(first, second, lines, tokens=10, start=(1, 1)):
    return {
        "firstFile": {"name": first, "start": start[0], "end": start[0] + lines},
        "secondFile": {"name": second, "start": start[1], "end": start[1] + lines},
        "format": "json",
        "lines": lines,
        "tokens": tokens,
    }


def test_two_near_identical_json_files_are_one_row():
    report = json.dumps({"duplicates": [_dup("a.json", "b.json", 370, 881, (35, 35))]})
    rows = parse_jscpd_json(report)
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["file"], row["line"], row["category"], row["bucket"]) == (
        "a.json",
        35,
        "data-clone",
        "consolidate",
    )
    assert row["owner"] == "b.json:35"
    assert row["extra"] == {"clone_lines": 370, "clone_tokens": 881}
    assert "b.json:35" in row["summary"] and "370 lines" in row["summary"]


def test_a_repeat_inside_one_json_file_is_no_row():
    report = json.dumps({"duplicates": [_dup("rep.json", "rep.json", 788, 1969)]})
    assert parse_jscpd_json(report) == []


def test_a_file_pair_with_several_blocks_is_one_row_for_the_largest():
    report = json.dumps(
        {
            "duplicates": [
                _dup("a.json", "b.json", 60, start=(1, 1)),
                _dup("b.json", "a.json", 300, start=(80, 90)),
                _dup("a.json", "b.json", 120, start=(500, 500)),
            ]
        }
    )
    rows = parse_jscpd_json(report)
    assert [(r["file"], r["line"], r["extra"]["clone_lines"]) for r in rows] == [
        ("b.json", 80, 300)
    ]
    assert rows[0]["owner"] == "a.json:90"


def test_no_json_duplicates_is_no_rows():
    assert parse_jscpd_json(json.dumps({"duplicates": []})) == []


def test_main_json_flag_selects_the_json_parser(tmp_path, capsys):
    report = tmp_path / "jscpd-report.json"
    report.write_text(json.dumps({"duplicates": [_dup("a.json", "b.json", 60)]}))
    main(["audit.py", "--json", str(report)])
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(r["category"], r["owner"]) for r in rows] == [("data-clone", "b.json:1")]
