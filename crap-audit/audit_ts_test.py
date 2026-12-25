import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
import audit
from crap_audit_test_support import assert_findings_schema

TS_FIXTURES = HERE / "fixtures" / "ts_sample_project"


def _load_ts_fixture():
    with (TS_FIXTURES / "crap_typescript.json").open(encoding="utf-8") as f:
        return json.load(f)


def test_normalize_ts_reproduces_captured_tool_crap_via_unchanged_score():
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)
    by_name = {r["name"]: r for r in result["ranking"]}

    captured_crap = {m["method"]: m["crap"] for m in report["methods"]}
    for name, row in by_name.items():
        assert round(row["crap"], 6) == round(captured_crap[name], 6), (
            name,
            row,
            captured_crap[name],
        )

    assert round(by_name["inner"]["crap"], 3) == 24.432
    assert by_name["uncoveredFn"]["crap"] == 20.0
    assert by_name["entirelyUncovered"]["crap"] == 6.0
    assert by_name["arrowFn"]["crap"] == 2.0
    assert by_name["outer"]["crap"] == 1.0
    assert by_name["branchlessFn"]["crap"] == 1.0


def test_normalize_ts_attributes_the_arrow_function():
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    by_name = {r["name"]: r for r in rows}

    assert "arrowFn" in by_name
    row = by_name["arrowFn"]
    assert row["file"] == "src/sample.ts"
    assert row["line"] == 36
    assert row["complexity"] == 2
    assert row["statement_coverage"] == 100.0
    assert row["branch_coverage"] == 100.0


def test_normalize_ts_branch_axis_lands_on_branch_not_statement():
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    by_name = {r["name"]: r for r in rows}

    inner = by_name["inner"]
    assert inner["branch_coverage"] == 20.0
    assert inner["statement_coverage"] == 100.0


def test_normalize_ts_missing_coverage_report_counts_as_zero_both_axes():
    report = {
        "status": "failed",
        "threshold": 6,
        "methods": [
            {
                "status": "skipped",
                "crap": None,
                "cc": 3,
                "cov": None,
                "covKind": "N/A",
                "method": "orphaned",
                "src": "src/orphan.ts",
                "lineStart": 5,
                "lineEnd": 9,
            }
        ],
    }
    rows = audit.normalize_ts(report)
    assert len(rows) == 1
    assert rows[0]["statement_coverage"] == 0.0
    assert rows[0]["branch_coverage"] == 0.0


def test_normalize_ts_structural_na_counts_as_fully_covered_both_axes():
    report = {
        "status": "passed",
        "threshold": 6,
        "methods": [
            {
                "status": "passed",
                "crap": 1,
                "cc": 1,
                "cov": 100,
                "covKind": "N/A",
                "method": "signatureOnly",
                "src": "src/orphan.ts",
                "lineStart": 12,
                "lineEnd": 12,
            }
        ],
    }
    rows = audit.normalize_ts(report)
    assert rows[0]["statement_coverage"] == 100.0
    assert rows[0]["branch_coverage"] == 100.0


def test_ts_findings_validate_against_findings_schema():
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)

    assert len(result["findings"]) == 2
    assert_findings_schema(result["findings"])


def _assert_axis_nulled(row, measured_axis, measured_value):
    axes = {"statement_coverage", "branch_coverage"}
    assert row[measured_axis] == measured_value
    unmeasured = (axes - {measured_axis}).pop()
    assert row[unmeasured] is None


def test_ts_findings_never_report_the_synthetic_unmeasured_axis():
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)
    by_name = {f["file"] + ":" + str(f["line"]): f for f in result["findings"]}

    _assert_axis_nulled(by_name["src/sample.ts:2"]["extra"], "branch_coverage", 20.0)
    _assert_axis_nulled(by_name["src/sample.ts:23"]["extra"], "statement_coverage", 0.0)


def test_ts_ranking_never_reports_the_synthetic_unmeasured_axis():
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)
    by_name = {r["name"]: r for r in result["ranking"]}

    _assert_axis_nulled(by_name["inner"], "branch_coverage", 20.0)
    _assert_axis_nulled(by_name["uncoveredFn"], "statement_coverage", 0.0)


def test_cli_main_ts_mode_prints_whole_score_result():
    out = subprocess.run(
        [
            sys.executable,
            HERE / "audit.py",
            "--ts",
            TS_FIXTURES / "crap_typescript.json",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    result = json.loads(out)
    assert set(result) == {"findings", "under_floor", "gates", "ranking"}
    assert len(result["findings"]) == 2
    assert {row["file"] for row in result["findings"]} == {"src/sample.ts"}
