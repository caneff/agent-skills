"""Tests for crap-audit's TypeScript path: normalize_ts feeding score(), and
the CLI's `--ts` mode.

Plain pytest asserts.
"""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import audit
from crap_audit_test_support import _assert_findings_schema

TS_FIXTURES = HERE / "fixtures" / "ts_sample_project"


def _load_ts_fixture():
    with (TS_FIXTURES / "crap_typescript.json").open(encoding="utf-8") as f:
        return json.load(f)


def test_normalize_ts_reproduces_captured_tool_crap_via_unchanged_score():
    """normalize_ts feeding the imported (not reimplemented) score()
    reproduces @barney-media/crap-typescript-core's own `crap` field for every
    measured row: the two coverage definitions agree."""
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
    """The fixture's arrow function is attributed a row at all, with the
    right file/line/complexity -- normalize_ts must not silently drop
    arrow-function methods the way a naive declaration-only walk would."""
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
    """Regression witness: the `kind == "branch"` arm must put the measured
    `cov` in branch_coverage and the synthetic 100.0 in statement_coverage,
    not the reverse -- with the fixture's only asymmetric branch row
    (`inner`, cov=20), swapping the two assignments changes both fields, so
    this fails if they're ever transposed."""
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    by_name = {r["name"]: r for r in rows}

    inner = by_name["inner"]
    assert inner["branch_coverage"] == 20.0
    assert inner["statement_coverage"] == 100.0


def test_normalize_ts_missing_coverage_report_counts_as_zero_both_axes():
    """A method the tool could not attribute any coverage to at all
    (cov=null, covKind="N/A", e.g. missing_report/unparseable_report/
    fnmap_conflict) counts as 0% covered on both axes, not skipped and not
    silently 100%, same as the Python path."""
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
    """A method with nothing to instrument at all (structural_na, e.g. an
    ambient/abstract signature) also reports cov=100/covKind="N/A" --
    distinct from the missing-report case above only by cov not being null.
    Trivially satisfied, same treatment as a branchless Python function."""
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
    """score() applied to normalize_ts's rows produces
    findings-schema-valid rows, same as the Python path."""
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)

    assert len(result["findings"]) == 2
    _assert_findings_schema(result["findings"])


def _assert_axis_nulled(row, measured_axis, measured_value):
    """The one home for the synthetic-axis-nulling assertion: whichever axis
    normalize_ts actually measured keeps its value, the other reads None —
    never the synthetic 100.0 filler `score()`'s min() ignores. Shared by
    the findings-extra and ranking-row variants of the same check."""
    axes = {"statement_coverage", "branch_coverage"}
    assert row[measured_axis] == measured_value
    unmeasured = (axes - {measured_axis}).pop()
    assert row[unmeasured] is None


def test_ts_findings_never_report_the_synthetic_unmeasured_axis():
    """normalize_ts fills the non-dominant axis with a synthetic 100.0 so
    score()'s min() ignores it -- that number must never leak into a
    finding's extra as if it were measured."""
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)
    by_name = {f["file"] + ":" + str(f["line"]): f for f in result["findings"]}

    _assert_axis_nulled(by_name["src/sample.ts:2"]["extra"], "branch_coverage", 20.0)
    _assert_axis_nulled(by_name["src/sample.ts:23"]["extra"], "statement_coverage", 0.0)


def test_ts_ranking_never_reports_the_synthetic_unmeasured_axis():
    """ranking.jsonl carries every row, not just findings -- the
    synthetic 100.0 filler must be nulled there too, not only in the
    findings extra. Otherwise ranking.jsonl (which score() emits verbatim
    as the calibration asset) leaks a fabricated coverage percentage."""
    report = _load_ts_fixture()
    rows = audit.normalize_ts(report)
    result = audit.score(rows)
    by_name = {r["name"]: r for r in result["ranking"]}

    _assert_axis_nulled(by_name["inner"], "branch_coverage", 20.0)
    _assert_axis_nulled(by_name["uncoveredFn"], "statement_coverage", 0.0)


def test_cli_main_ts_mode_prints_whole_score_result():
    """The thin CLI's `--ts <report.json>` mode reads the captured tool
    report and prints the whole score() result -- findings, under_floor,
    gates, and ranking -- as one JSON object."""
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
