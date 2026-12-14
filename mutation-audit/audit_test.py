"""Tests for mutation-audit's parsers and candidate selection, in process.

One pytest function per behaviour, so a failure names the behaviour that broke.
These were `audit.py`'s `_selfcheck` checks. The `--run` suite is
`audit_run_test.py`.
"""

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from audit import (
    Inconclusive,
    main,
    no_test_modules,
    parse_mutmut_results,
    parse_stryker_report,
    suggest_candidates,
)
from mutation_audit_test_support import JS_FIXTURES, stryker_report


def test_parsing():
    sample = "\n".join(
        [
            "    sample.x_is_adult__mutmut_1: killed",
            "    sample.x_is_adult__mutmut_2: killed",
            "    sample.x_clamp__mutmut_1: survived",
            "    sample.x_clamp__mutmut_2: survived",
            "    sample.x_scale__mutmut_1: no tests",
        ]
    )
    rows = parse_mutmut_results(sample)
    assert len(rows) == 3, rows

    assert rows[0]["file"] == "sample.py"
    assert rows[0]["line"] is None
    assert rows[0]["bucket"] == "rewrite"
    assert rows[0]["category"] == "surviving-mutant"
    assert rows[0]["extra"]["mutant"] == "sample.x_clamp__mutmut_1"
    assert rows[0]["extra"]["killed"] is False
    assert rows[0]["extra"]["survived"] is True
    assert rows[0]["extra"]["killed_count"] == 2
    assert rows[0]["extra"]["survived_count"] == 2
    assert rows[0]["extra"]["no_coverage_count"] == 1
    assert rows[0]["failure"] == ""

    assert rows[1]["extra"]["mutant"] == "sample.x_clamp__mutmut_2"

    # `no tests` is mutmut's own marker that no test reaches the mutant —
    # a no-coverage survivor, distinct from a covered-but-under-asserted one.
    nc = rows[2]
    assert nc["bucket"] == "no-coverage", nc
    assert nc["extra"]["mutant"] == "sample.x_scale__mutmut_1"
    assert nc["extra"]["survived"] is False
    assert nc["extra"]["no_coverage_count"] == 1
    assert nc["failure"] == ""

    no_survivors = parse_mutmut_results("    sample.x_is_adult__mutmut_1: killed")
    assert no_survivors == []


def test_candidate_selection():
    paths = [
        "pkg/widget.py",
        "pkg/test_widget.py",
        "pkg/helper.py",  # no sibling test -> not a candidate
        "pkg/__init__.py",
        "pkg/gadget.py",
        "pkg/gadget_test.py",
        "pkg/fixtures/sample.py",  # fixture dir -> skipped
        "pkg/fixtures/test_sample.py",
        "vendor/lib/thing.py",
        "vendor/lib/test_thing.py",
        "pkg/test_widget_orphan.py",  # a test file itself -> not a candidate
    ]
    candidates = suggest_candidates(paths)
    assert candidates == ["pkg/gadget.py", "pkg/widget.py"], candidates

    assert suggest_candidates([]) == []
    assert (
        suggest_candidates(["only.py"]) == []
    )  # no sibling test -> no candidates, not an error

    # no_test_modules is the strict inverse of suggest_candidates' sibling
    # filter: the same worthy-module set, kept only when NO sibling test
    # exists. widget/gadget have tests; helper is worthy but testless; the
    # rest (init, fixture, vendor, test files) aren't worthy modules at all.
    assert no_test_modules(paths) == ["pkg/helper.py"], no_test_modules(paths)
    assert no_test_modules([]) == []
    assert no_test_modules(["only.py"]) == ["only.py"]  # worthy, no sibling test
    assert no_test_modules(["pkg/test_only.py"]) == []  # a test file is not worthy
    # The two partition the worthy universe: no module is in both.
    assert not (set(suggest_candidates(paths)) & set(no_test_modules(paths)))


def test_src_tests_layout():
    paths = [
        "src/kit/cpsat.py",
        "tests/test_cpsat.py",
        "src/kit/sub/deep.py",
        "tests/kit/sub/test_deep.py",
        "src/kit/flatsuffix.py",
        "tests/flatsuffix_test.py",
        "src/kit/mirsuffix.py",
        "tests/kit/mirsuffix_test.py",
        "nosrc/sub/inner.py",
        "tests/nosrc/sub/test_inner.py",
        "src/kit/lone.py",
        "src/kit/__init__.py",
        "tests/test_other.py",
        "flat/mod.py",
        "tests/test_mod.py",
    ]
    assert suggest_candidates(paths) == [
        "flat/mod.py",
        "nosrc/sub/inner.py",
        "src/kit/cpsat.py",
        "src/kit/flatsuffix.py",
        "src/kit/mirsuffix.py",
        "src/kit/sub/deep.py",
    ], suggest_candidates(paths)
    assert no_test_modules(paths) == ["src/kit/lone.py"], no_test_modules(paths)


def test_cli_path():
    with tempfile.TemporaryDirectory() as tmpdir:
        pkg_dir = Path(tmpdir) / "pkg"
        pkg_dir.mkdir()
        pair_count = 7
        for i in range(pair_count):
            with (pkg_dir / f"mod_{i}.py").open("w", encoding="utf-8") as f:
                f.write("# module\n")
            with (pkg_dir / f"test_mod_{i}.py").open("w", encoding="utf-8") as f:
                f.write("# test\n")
        # Two worthy modules with no sibling test — the no-test case.
        lonely_count = 2
        for i in range(lonely_count):
            with (pkg_dir / f"lonely_{i}.py").open("w", encoding="utf-8") as f:
                f.write("# module, no test\n")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["audit.py", "--suggest", tmpdir])
        lines = [line for line in buf.getvalue().splitlines() if line.strip()]
        printed = [json.loads(line)["candidate"] for line in lines]
        assert len(printed) == pair_count, printed  # --suggest must not cap output

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["audit.py", "--no-tests", tmpdir])
        report = json.loads(buf.getvalue())
        assert report["no_tests"] == ["pkg/lonely_0.py", "pkg/lonely_1.py"], report
        # total = worthy source modules = tested pairs + the testless ones.
        assert report["total"] == pair_count + lonely_count, report


def test_stryker_parsing():
    """The captured StrykerJS report (`fixtures/js/stryker-report.json`, a real
    run of `sample.mjs`) maps survivors to `rewrite`, `NoCoverage` to
    `no-coverage`, and counts `Killed` into the tally."""
    with (JS_FIXTURES / "stryker-report.json").open(encoding="utf-8") as f:
        text = f.read()
    rows = parse_stryker_report(text)
    got = [(r["bucket"], r["file"], r["line"], r["extra"]["mutant"]) for r in rows]
    assert got == [
        ("rewrite", "sample.mjs", 6, "sample.mjs:6:ConditionalExpression#7"),
        ("rewrite", "sample.mjs", 6, "sample.mjs:6:EqualityOperator#8"),
        ("rewrite", "sample.mjs", 7, "sample.mjs:7:ConditionalExpression#11"),
        ("rewrite", "sample.mjs", 7, "sample.mjs:7:EqualityOperator#12"),
        ("no-coverage", "sample.mjs", 11, "sample.mjs:11:BlockStatement#14"),
        ("no-coverage", "sample.mjs", 12, "sample.mjs:12:ArithmeticOperator#15"),
    ], got
    for r in rows:
        assert r["category"] == "surviving-mutant", r
        assert r["failure"] == "", r
        assert r["extra"]["killed"] is False, r
        assert (
            r["extra"]["killed_count"],
            r["extra"]["survived_count"],
            r["extra"]["no_coverage_count"],
        ) == (10, 4, 2), r["extra"]
    assert [r["extra"]["survived"] for r in rows] == [True] * 4 + [False] * 2


def test_stryker_timeout_counts_killed_and_unjudged_statuses_stop():
    """`Timeout` is a kill (a hung mutant was caught); a `RuntimeError` mutant
    was never tested, so it must not pass as killed (the shared-sandbox trap),
    and a report with no mutant at all is not a clean run."""
    assert parse_stryker_report(stryker_report("Killed", "Timeout")) == []
    rows = parse_stryker_report(stryker_report("Timeout", "Killed", "Survived"))
    assert len(rows) == 1 and rows[0]["extra"]["killed_count"] == 2, rows
    # Stryker's own score leaves CompileError and Ignored out of the tally.
    assert (
        parse_stryker_report(stryker_report("Killed", "CompileError", "Ignored")) == []
    )
    for status in ("RuntimeError", "Pending", "Mystery"):
        try:
            parse_stryker_report(stryker_report("Killed", status))
        except Inconclusive as e:
            assert status in str(e), e
        else:
            raise AssertionError(f"{status} mutant was accepted")
    # Nothing judged is not a clean run: no mutant, or only unjudged ones.
    for bad in (
        "",
        "not json",
        "{}",
        stryker_report(),
        stryker_report("Ignored", "CompileError"),
    ):
        try:
            parse_stryker_report(bad)
        except Inconclusive:
            pass
        else:
            raise AssertionError(f"report {bad!r} was accepted as a run")


def test_js_candidate_selection():
    paths = [
        "x.mjs",
        "x.test.mjs",
        "lone.mjs",
        "sub/y.js",
        "sub/y.test.js",
        "fixtures/z.mjs",
        "fixtures/z.test.mjs",
        "node_modules/q/q.mjs",
        "node_modules/q/q.test.mjs",
        "pkg/w.py",
        "pkg/test_w.py",
    ]
    assert suggest_candidates(paths) == ["pkg/w.py", "sub/y.js", "x.mjs"], (
        suggest_candidates(paths)
    )
    assert no_test_modules(paths) == ["lone.mjs"], no_test_modules(paths)
    with tempfile.TemporaryDirectory() as root:
        for name in (
            "x.mjs",
            "x.test.mjs",
            ".stryker-tmp/x.mjs",
            ".stryker-tmp/x.test.mjs",
        ):
            (Path(root) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(root) / name).touch()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["audit.py", "--suggest", root])
        assert [json.loads(l)["candidate"] for l in buf.getvalue().splitlines()] == [
            "x.mjs"
        ], buf.getvalue()
        # The no-test stat counts JS modules in the same universe.
        for name in ("lone.mjs", "x.test.mjs"):
            (Path(root) / name).touch()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["audit.py", "--no-tests", root])
        assert json.loads(buf.getvalue()) == {"no_tests": ["lone.mjs"], "total": 2}, (
            buf.getvalue()
        )
