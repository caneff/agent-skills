"""Tests for `audit_record`: the HTML heading parser and the rendered findings."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
import agy_record
import audit_record


def _model(**kw):
    base = {
        "sweep_id": "s",
        "timestamp": "t",
        "sha": "abc",
        "clean": "yes",
        "stored_path": "p",
        "ran": ["x"],
        "skipped": {},
        "failed": {},
        "findings": {},
        "no_log": {},
        "suppressed": 0,
        "suppression_unreported": [],
        "headings": {},
        "synthesis": "",
    }
    return audit_record.RecordModel(**{**base, **kw})


def test_a_record_with_nothing_dropped_is_the_record_without_match_lines():
    assert audit_record.build(_model()) == [
        "# Audit record\n\n- Sweep: s\n- Time: t\n- Audited commit: abc\n"
        "- Worktree clean: yes\n- Stored sweep: p\n\n## Audits\n\nAudits run: x\n\n"
        "Suppressed by .audit-ignore.md: 0\n\n## Findings (0)\n\n"
        "## Synthesis\n\nnone: the synthesis pass wrote nothing"
    ]


def test_report_headings_takes_h1_to_h3_in_order_with_whitespace_collapsed():
    html_text = "<h1>Top\n  level</h1><p>x</p><h2>Second <em>one</em></h2><h3>Third</h3><h4>no</h4>"
    assert audit_record.report_headings(html_text) == [
        "Top level",
        "Second one",
        "Third",
    ]


def test_report_headings_skips_an_empty_heading_and_text_outside_headings():
    assert audit_record.report_headings("<h2>  </h2><p>body</p><h2></h2>") == []
    assert audit_record.report_headings("") == []


def test_report_headings_closes_a_heading_at_its_end_tag_only():
    assert audit_record.report_headings("<h2>a</h2>stray<h3>b</h3>") == ["a", "b"]


def test_build_renders_a_corrupt_line_string_verbatim():
    body = audit_record.build(_model(findings={"x": ["line 3: not json"]}))[0]
    assert (
        "unparseable line in findings.jsonl, kept verbatim: `line 3: not json`" in body
    )


def test_build_renders_a_finding_row():
    row = {
        "file": "a.py",
        "line": 3,
        "summary": "bad",
        "failure": "breaks",
        "after": "fix",
        "bucket": "b",
        "category": "c",
    }
    body = audit_record.build(_model(findings={"x": [row]}))[0]
    assert (
        "- `a.py:3` — bad [b/c]" in body
        and "Problem: breaks" in body
        and "Suggestion: fix" in body
    )


def test_a_skipped_quota_audit_is_filed_with_the_status_once():
    outcome = {"status": "skipped", "reason": "skipped: agy quota reached"}
    assert agy_record.status_line(outcome) == "skipped: agy quota reached"
    assert agy_record.status_line({"status": "failed", "reason": "x"}) == "failed: x"
    assert agy_record.status_line({"status": "done", "reason": ""}) == "done"


def test_an_audit_whose_logs_were_not_compared_is_filed_not_compared_never_0(tmp_path):
    outcomes = {"x": {"status": "done", "reason": ""}}  # no findings logs at all
    got = agy_record.fields(str(tmp_path), outcomes)
    assert got["agy_only"] == {}
    body = audit_record.build(_model(**got))[0]
    assert "- x: done, agy-only findings: not compared" in body
    assert "agy-only findings: 0" not in body


def test_a_compared_audit_is_filed_with_its_agy_only_count():
    body = audit_record.build(_model(agy={"x": "done"}, agy_only={"x": 0}))[0]
    assert "- x: done, agy-only findings: 0" in body
