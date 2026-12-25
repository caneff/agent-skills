#!/usr/bin/env python3
"""Pass one of crap-audit: every function's CRAP, CC² × (1 − coverage)³ +
CC, from captured radon and coverage.py JSON. `normalize` and `score` run no
subprocess, so fixtures test them offline.

`normalize` joins the two on (file, start line): coverage.py's `start_line`
equals radon's `lineno` (verified on the `research/crap-python-tooling`
branch, commit `a95d390`), so nested-function names never need matching. A
function absent from coverage.json counts as 0% covered."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "all-audits" / "harness"))
import auditlib

FLOOR = 15
CLASSIC_GATE = 30
UNDER_FLOOR_SAMPLE = 5


def _flatten_radon(entries):
    """Radon `cc -j` entries -> unique (name, lineno, complexity) rows.
    radon lists a class method both at top level and under its class's
    `methods`; the first wins."""
    return list(dict.fromkeys(_walk_radon(entries)))


def _walk_radon(entries):
    """Radon `cc -j` entries -> (name, lineno, complexity) rows. A `class`
    entry is a rollup, so only its `methods` are taken; `closures` are
    walked because radon lists a nested function nowhere else."""
    rows = []
    for entry in entries:
        if entry["type"] in ("function", "method"):
            rows.append((entry["name"], entry["lineno"], entry["complexity"]))
            rows.extend(_walk_radon(entry.get("closures", [])))
        elif entry["type"] == "class":
            rows.extend(_walk_radon(entry.get("methods", [])))
    return rows


def normalize(radon_json, coverage_json):
    """Captured radon + coverage.py JSON -> one row per function: file,
    name, line, complexity, statement_coverage, branch_coverage (0-100
    floats). coverage.py reports 100.0 branch coverage for a function with
    no branches, so min() needs no special case."""
    rows = []
    files = coverage_json.get("files", {})
    matched_files = 0
    for file, entries in radon_json.items():
        # coverage.py's `""` entry is the module summary, always
        # `start_line: 1`: joined on, a function defined on line 1 would
        # inherit the module's coverage.
        by_line = {
            func["start_line"]: func["summary"]
            for cov_name, func in files.get(file, {}).get("functions", {}).items()
            if cov_name
        }
        if file in files:
            matched_files += 1
        for name, lineno, complexity in _flatten_radon(entries):
            summary = by_line.get(lineno)
            stmt_cov = summary["percent_covered"] if summary else 0.0
            branch_cov = summary["percent_branches_covered"] if summary else 0.0
            rows.append(
                {
                    "file": file,
                    "name": name,
                    "line": lineno,
                    "complexity": complexity,
                    "statement_coverage": stmt_cov,
                    "branch_coverage": branch_cov,
                }
            )
    if radon_json and files and matched_files == 0:
        raise ValueError(
            "radon and coverage.json share no file keys — "
            f"radon: {sorted(radon_json)[:3]}..., coverage: {sorted(files)[:3]}...; "
            "likely an absolute-vs-relative path mismatch between the two tool "
            "invocations. Every function would silently read as 0% covered; "
            "refusing to score on that."
        )
    # A radon file with no coverage entry is legal: never imported (real 0%)
    # or outside coverage's `source`. But one whose basename matches a
    # coverage-only file is the same file spelled two ways, and every
    # function in it would read as 0% covered.
    unmatched_radon = set(radon_json) - set(files)
    unmatched_coverage_basenames = {Path(f).name for f in set(files) - set(radon_json)}
    collided = {
        f for f in unmatched_radon if Path(f).name in unmatched_coverage_basenames
    }
    if collided:
        raise ValueError(
            f"radon file(s) {sorted(collided)} share a basename with an "
            "unmatched coverage.json file but not the exact key — likely "
            "the same file under two path spellings between the two tool "
            "invocations. Refusing to silently score it 0% covered."
        )
    return rows


def normalize_ts(report_json):
    """Captured `@barney-media/crap-typescript-core` `--format json` report ->
    the rows `normalize` produces. The report gives only the lower axis
    (`cov`, `covKind`), so the other is filled with 100.0, which cannot win
    `score()`'s min. `cov is None` is missing data: 0% both axes. `cov == 100`
    with `covKind == "N/A"` is nothing to instrument: 100% both axes."""
    rows = []
    for method in report_json["methods"]:
        cov = method["cov"]
        kind = method["covKind"]
        if cov is None:
            stmt_cov = branch_cov = 0.0
            axis = "both"
        elif kind == "stmt":
            stmt_cov, branch_cov = float(cov), 100.0
            axis = "stmt"
        elif kind == "branch":
            stmt_cov, branch_cov = 100.0, float(cov)
            axis = "branch"
        else:
            stmt_cov = branch_cov = 100.0
            axis = "both"
        rows.append(
            {
                "file": method["src"],
                "name": method["method"],
                "line": method["lineStart"],
                "complexity": method["cc"],
                "statement_coverage": stmt_cov,
                "branch_coverage": branch_cov,
                "coverage_axis": axis,
            }
        )
    return rows


def _effective_coverage(row):
    return min(row["statement_coverage"], row["branch_coverage"]) / 100.0


def _crap(complexity, coverage):
    return complexity**2 * (1 - coverage) ** 3 + complexity


def _category(complexity, coverage):
    penalty = complexity**2 * (1 - coverage) ** 3
    return "low-coverage" if penalty >= complexity else "high-complexity"


def _bucket(crap):
    return "critical" if crap >= CLASSIC_GATE else "hotspot"


def _recommend(complexity, category):
    """`projected_crap` is bare complexity: at full coverage the penalty term
    vanishes."""
    if category == "high-complexity":
        action = "simplify"
    elif complexity >= CLASSIC_GATE:
        action = "write tests and simplify"
    else:
        action = "write tests"
    return {"action": action, "projected_crap": complexity}


def score(rows, floor=FLOOR):
    """Score every row. Returns {findings, under_floor: {count, sample},
    gates, ranking}; `ranking` carries every row, `findings` only those at
    or above `floor`."""
    ranking = []
    for row in rows:
        coverage = _effective_coverage(row)
        crap = _crap(row["complexity"], coverage)
        # `coverage_axis` (TS rows) names the measured axis; the other holds a
        # synthetic 100.0, nulled here so it is never reported as a real
        # percentage, ranking included.
        axis = row.get("coverage_axis", "both")
        ranking.append(
            {
                **row,
                "statement_coverage": row["statement_coverage"]
                if axis in ("both", "stmt")
                else None,
                "branch_coverage": row["branch_coverage"]
                if axis in ("both", "branch")
                else None,
                "coverage": coverage,
                "crap": crap,
            }
        )
    ranking.sort(key=lambda r: r["crap"], reverse=True)

    findings = []
    under_floor = []
    for r in ranking:
        if r["crap"] >= floor:
            category = _category(r["complexity"], r["coverage"])
            findings.append(
                auditlib.finding(
                    _bucket(r["crap"]),
                    r["file"],
                    r["line"],
                    category,
                    f"{r['name']} scores CRAP {r['crap']:.1f} "
                    f"(complexity {r['complexity']}, coverage {r['coverage'] * 100:.0f}%)",
                    f"a change to {r['name']} is both likely to break "
                    "something and unlikely to be caught by a test",
                    complexity=r["complexity"],
                    statement_coverage=r["statement_coverage"],
                    branch_coverage=r["branch_coverage"],
                    coverage=r["coverage"],
                    crap=r["crap"],
                    recommendation=_recommend(r["complexity"], category),
                )
            )
        else:
            under_floor.append(r)

    max_crap = ranking[0]["crap"] if ranking else 0
    gates = {"classic": CLASSIC_GATE, "above_current_max": int(max_crap) + 1}

    return {
        "findings": findings,
        "under_floor": {
            "count": len(under_floor),
            "sample": under_floor[:UNDER_FLOOR_SAMPLE],
        },
        "gates": gates,
        "ranking": ranking,
    }


def _parse_default(radon_text, coverage_text):
    """`run_cli`'s `parse` for the two-file path: a one-element list, so
    the whole `score()` result prints as one JSON object."""
    return [score(normalize(json.loads(radon_text), json.loads(coverage_text)))]


def main(argv):
    if argv[1:2] == ["--ts"]:
        if len(argv) < 3:
            print("usage: audit.py --ts <crap_typescript.json>", file=sys.stderr)
            sys.exit(1)
        report_json = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        print(json.dumps(score(normalize_ts(report_json))))
        return
    auditlib.run_cli(
        argv,
        _parse_default,
        nargs=2,
        usage="usage: audit.py <radon.json> <coverage.json> | --ts <ts.json>",
    )


if __name__ == "__main__":
    main(sys.argv)
