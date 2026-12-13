"""The second opinion's comparison (#2481): the pure function, then
`driver.py sweep --second-opinion` as a subprocess with both fakes copying set
findings files."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import second_opinion
from agy_half_test import _index, _sweep


def _row(file="a.py", category="c", line=10, bucket="x"):
    return {"file": file, "category": category, "line": line, "bucket": bucket}


def _log(tmp_path, name, rows):
    path = tmp_path / name
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def _compare(tmp_path, claude, agy, kept=()):
    return second_opinion.compare(
        _log(tmp_path, "c.jsonl", claude), _log(tmp_path, "a.jsonl", agy), kept
    )


def test_lines_three_apart_match_and_four_apart_do_not(tmp_path):
    near = _compare(tmp_path, [_row(line=10)], [_row(line=13)])
    assert (len(near.both), near.claude_only, near.agy_only) == (1, [], [])
    far = _compare(tmp_path, [_row(line=10)], [_row(line=14)])
    assert (far.both, len(far.claude_only), len(far.agy_only)) == ([], 1, 1)


def test_file_and_category_must_match_but_bucket_need_not(tmp_path):
    same = _compare(tmp_path, [_row(bucket="a")], [_row(bucket="b")])
    assert len(same.both) == 1
    other = _compare(tmp_path, [_row(file="a.py")], [_row(file="b.py")])
    assert other.both == []
    other = _compare(tmp_path, [_row(category="c")], [_row(category="d")])
    assert other.both == []


def test_matching_is_one_to_one_nearest_line_first(tmp_path):
    c = _compare(tmp_path, [_row(line=10), _row(line=12)], [_row(line=11)])
    assert len(c.both) == 1 and len(c.claude_only) == 1 and c.agy_only == []
    # the agy row at 12 is nearer to claude 12 than claude 10 is to it
    c = _compare(tmp_path, [_row(line=10), _row(line=12)], [_row(line=12)])
    assert [r["line"] for r in c.both] == [12]
    assert [r["line"] for r in c.claude_only] == [10]


def test_unreadable_rows_are_counted_not_matched(tmp_path):
    path = tmp_path / "c.jsonl"
    path.write_text(
        json.dumps(_row()) + '\nnot json\n[1]\n{"file": "a.py", "category": "c"}\n'
    )
    agy = _log(tmp_path, "a.jsonl", [_row()])
    c = second_opinion.compare(path, agy, ())
    assert len(c.both) == 1 and c.unreadable == 3
    assert "3 unreadable rows" in second_opinion.render(c)


def test_kept_bucket_rows_are_left_out(tmp_path):
    c = _compare(tmp_path, [_row(bucket="Keep")], [_row(bucket="keep")], ("keep",))
    assert (c.both, c.claude_only, c.agy_only, c.unreadable) == ([], [], [], 0)


def test_a_missing_log_is_not_compared(tmp_path):
    only = _log(tmp_path, "c.jsonl", [_row()])
    assert second_opinion.compare(only, tmp_path / "none", ()) is None
    assert second_opinion.compare(tmp_path / "none", only, ()) is None
    assert second_opinion.NOT_COMPARED in second_opinion.render(None)


def _sides(tmp_path, claude, agy):
    return {
        "FAKE_CLAUDE_FINDINGS_FILE": str(_log(tmp_path, "cf.jsonl", claude)),
        "FAKE_AGY_FINDINGS_FILE": str(_log(tmp_path, "af.jsonl", agy)),
    }


def test_the_index_lists_both_claude_only_and_agy_only(tmp_path):
    env = _sides(
        tmp_path,
        [_row("shared.py"), _row("claude.py")],
        [_row("shared.py", line=11), _row("agy.py")],
    )
    r, _, out = _sweep(tmp_path, "dead-code", **env)
    assert r.returncode == 0, r.stdout + r.stderr
    text = _index(out)
    assert "<p>Both (1)</p><ul><li>shared.py:10 c</li></ul>" in text
    assert "<p>Claude only (1)</p><ul><li>claude.py:10 c</li></ul>" in text
    assert "<p>agy only (1)</p><ul><li>agy.py:10 c</li></ul>" in text
    assert "unreadable" not in text


def test_an_ignored_agy_row_is_in_no_list_and_lands_in_its_dropped_file(tmp_path):
    env = _sides(
        tmp_path,
        [_row("shared.py"), _row("gone.py", category="drop")],
        [_row("shared.py"), _row("gone.py", category="drop")],
    )

    def ignore(tmp):
        Path(tmp, ".audit-ignore.md").write_text(
            "### gone\n- match: dead-code drop gone.py\n"
        )

    r, _, out = _sweep(tmp_path, "dead-code", setup=ignore, **env)
    assert r.returncode == 0, r.stdout + r.stderr
    text = _index(out)
    assert "gone.py" not in text and "Both (1)" in text
    dropped = Path(out, "collection", "agy", "dead-code", "findings.ignored.jsonl")
    assert "gone.py" in dropped.read_text()


def test_an_audit_with_no_findings_log_reads_not_compared(tmp_path):
    r, _, out = _sweep(tmp_path, "mechanism-audit")
    assert r.returncode == 0, r.stdout + r.stderr
    assert second_opinion.NOT_COMPARED in _index(out)


def test_a_failed_agy_run_shows_no_comparison_note(tmp_path):
    r, _, out = _sweep(tmp_path, "dead-code", FAKE_AGY_EXIT="3")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not compared" not in _index(out) and "Both (" not in _index(out)


def test_a_sweep_without_the_flag_renders_no_comparison(tmp_path):
    env = _sides(tmp_path, [_row()], [_row()])
    r, _, out = _sweep(tmp_path, "dead-code", flag=False, **env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Both (" not in _index(out) and "Second opinion" not in _index(out)


def test_a_log_that_cannot_be_read_is_not_a_missing_one(tmp_path):
    only = _log(tmp_path, "c.jsonl", [_row()])
    unreadable = tmp_path / "a.jsonl"
    unreadable.mkdir()  # exists, but opening it raises IsADirectoryError
    c = second_opinion.compare(only, unreadable, ())
    assert c is not None and "IsADirectoryError" in c.error
    text = second_opinion.render(c)
    assert "IsADirectoryError" in text and second_opinion.NOT_COMPARED not in text
