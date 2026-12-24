import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
import audit
from crap_audit_test_support import assert_findings_schema

FIXTURES = HERE / "fixtures" / "sample_project"


def _load_fixture():
    radon_json = json.loads((FIXTURES / "radon.json").read_text(encoding="utf-8"))
    coverage_json = json.loads((FIXTURES / "coverage.json").read_text(encoding="utf-8"))
    return radon_json, coverage_json


def _parse_answer_key(path):
    import re

    rows = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        name = re.match(r"`([^`]+)`", cells[0]).group(1)
        crap = float(re.search(r"\*\*([\d.]+)\*\*", cells[-2]).group(1))
        bucket_match = re.match(r"`([^`]+)`", cells[-1])
        bucket = bucket_match.group(1) if bucket_match else "under-floor"
        rows[name] = (crap, bucket)
    return rows


def test_matches_answer_key_md_table():
    radon_json, coverage_json = _load_fixture()
    rows = audit.normalize(radon_json, coverage_json)
    result = audit.score(rows)
    by_name = {r["name"]: r for r in result["ranking"]}
    findings_by_line = {f["line"]: f for f in result["findings"]}

    key = _parse_answer_key(FIXTURES / "answer-key.md")
    assert key, "answer-key.md table did not parse to any rows"

    ranked_names = [r["name"] for r in result["ranking"]]
    assert ranked_names == list(key), ranked_names

    for name, (crap, bucket) in key.items():
        assert round(by_name[name]["crap"], 3) == crap, name
        if bucket == "under-floor":
            assert by_name[name]["crap"] < audit.FLOOR, name
        else:
            finding = findings_by_line[by_name[name]["line"]]
            assert finding["bucket"] == bucket, name


def test_nested_uncovered_and_branchless_score_per_spec():
    radon_json, coverage_json = _load_fixture()
    rows = audit.normalize(radon_json, coverage_json)
    by_name = {r["name"]: r for r in rows}

    assert by_name["inner"]["complexity"] == 6
    assert by_name["inner"]["line"] == 2

    assert by_name["entirely_uncovered"]["statement_coverage"] == 0.0
    assert by_name["entirely_uncovered"]["branch_coverage"] == 0.0

    ranked = {r["name"]: r for r in audit.score(rows)["ranking"]}
    assert ranked["branchless_fn"]["crap"] == ranked["branchless_fn"]["complexity"]


def _radon_class_fixture():
    """radon `cc -j` as it really emits a class: the method appears flat at
    top level AND under the class's `methods`; a closure appears under its
    function's `closures` in both places."""
    method = {
        "type": "method",
        "name": "handle",
        "lineno": 10,
        "complexity": 3,
        "classname": "C",
        "closures": [
            {"type": "function", "name": "inner", "lineno": 12, "complexity": 1}
        ],
    }
    return [
        {
            "type": "function",
            "name": "top",
            "lineno": 1,
            "complexity": 2,
            "closures": [],
        },
        method,
        {
            "type": "class",
            "name": "C",
            "lineno": 8,
            "complexity": 4,
            "methods": [method],
        },
    ]


def test_flatten_radon_takes_a_class_method_once():
    rows = audit._flatten_radon(_radon_class_fixture())
    assert sorted(rows, key=lambda r: r[1]) == [
        ("top", 1, 2),
        ("handle", 10, 3),
        ("inner", 12, 1),
    ]


def test_normalize_and_score_count_each_class_method_once():
    cov = {"files": {"m.py": {"functions": {}}}}
    rows = audit.normalize({"m.py": _radon_class_fixture()}, cov)
    assert [(r["name"], r["line"]) for r in rows].count(("handle", 10)) == 1
    assert len(rows) == 3


def test_cli_scored_count_counts_each_class_method_once(tmp_path):
    radon = tmp_path / "radon.json"
    cov = tmp_path / "coverage.json"
    radon.write_text(json.dumps({"m.py": _radon_class_fixture()}), encoding="utf-8")
    cov.write_text(json.dumps({"files": {"m.py": {"functions": {}}}}), encoding="utf-8")
    out = subprocess.run(
        [
            sys.executable,
            HERE / "audit.py",
            str(radon),
            str(cov),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    ranking = json.loads(out)["ranking"]
    assert [(r["name"], r["line"]) for r in ranking].count(("handle", 10)) == 1
    assert len(ranking) == 3


def test_line1_function_does_not_inherit_module_summary():
    """A function starting on line 1 must not join on the module's `""`
    summary, also at start_line 1: a 0%-covered function would read as
    100% covered. The committed capture has the collision too, but both
    summaries there are 100/100, so it cannot catch the bug: hence the
    synthetic pair."""
    _, real_coverage = _load_fixture()
    real_functions = real_coverage["files"]["sample.py"]["functions"]
    assert real_functions[""]["start_line"] == 1, "module-scope entry is not at line 1"
    assert list(real_functions)[-1] == "", "module-scope entry is not emitted last"
    assert real_functions["outer"]["start_line"] == 1, (
        "fixture lost its line-1 collision"
    )

    radon_json = {
        "m.py": [
            {
                "type": "function",
                "name": "first",
                "lineno": 1,
                "complexity": 4,
                "closures": [],
            }
        ]
    }
    coverage_json = {
        "files": {
            "m.py": {
                "functions": {
                    "first": {
                        "start_line": 1,
                        "summary": {
                            "percent_covered": 0.0,
                            "percent_branches_covered": 0.0,
                        },
                    },
                    "": {
                        "start_line": 1,
                        "summary": {
                            "percent_covered": 100.0,
                            "percent_branches_covered": 100.0,
                        },
                    },
                }
            }
        }
    }
    rows = audit.normalize(radon_json, coverage_json)
    assert rows[0]["statement_coverage"] == 0.0
    assert rows[0]["branch_coverage"] == 0.0

    result = audit.score(rows, floor=1)
    assert result["findings"][0]["extra"]["crap"] == 20.0


def test_normalize_raises_on_zero_matched_files_when_both_sides_nonempty():
    radon_json = {
        "/abs/path/m.py": [
            {
                "type": "function",
                "name": "f",
                "lineno": 1,
                "complexity": 2,
                "closures": [],
            }
        ]
    }
    coverage_json = {
        "files": {
            "m.py": {
                "functions": {
                    "f": {
                        "start_line": 1,
                        "summary": {
                            "percent_covered": 50.0,
                            "percent_branches_covered": 50.0,
                        },
                    }
                }
            }
        }
    }
    with pytest.raises(ValueError):
        audit.normalize(radon_json, coverage_json)


def test_normalize_raises_on_partial_basename_collision_between_unmatched_files():
    radon_json = {
        "a.py": [
            {
                "type": "function",
                "name": "f",
                "lineno": 1,
                "complexity": 1,
                "closures": [],
            }
        ],
        "/abs/path/b.py": [
            {
                "type": "function",
                "name": "g",
                "lineno": 1,
                "complexity": 1,
                "closures": [],
            }
        ],
    }
    coverage_json = {
        "files": {
            "a.py": {
                "functions": {
                    "f": {
                        "start_line": 1,
                        "summary": {
                            "percent_covered": 100.0,
                            "percent_branches_covered": 100.0,
                        },
                    }
                }
            },
            "b.py": {
                "functions": {
                    "g": {
                        "start_line": 1,
                        "summary": {
                            "percent_covered": 100.0,
                            "percent_branches_covered": 100.0,
                        },
                    }
                }
            },
        }
    }
    with pytest.raises(ValueError):
        audit.normalize(radon_json, coverage_json)


def test_normalize_raises_on_collision_when_coverage_key_is_the_full_path():

    def one_function(name):
        return {
            "type": "function",
            "name": name,
            "lineno": 1,
            "complexity": 1,
            "closures": [],
        }

    def covered(name):
        return {
            "functions": {
                name: {
                    "start_line": 1,
                    "summary": {
                        "percent_covered": 100.0,
                        "percent_branches_covered": 100.0,
                    },
                }
            }
        }

    radon_json = {"a.py": [one_function("f")], "b.py": [one_function("g")]}
    coverage_json = {"files": {"a.py": covered("f"), "/abs/path/b.py": covered("g")}}
    with pytest.raises(ValueError):
        audit.normalize(radon_json, coverage_json)


def test_findings_validate_against_findings_schema():
    radon_json, coverage_json = _load_fixture()
    rows = audit.normalize(radon_json, coverage_json)
    result = audit.score(rows)

    assert len(result["findings"]) == 2
    assert_findings_schema(result["findings"])
    for finding in result["findings"]:
        assert isinstance(finding["line"], int)
        assert "extra" in finding and isinstance(finding["extra"], dict)

    by_line = {f["line"]: f for f in result["findings"]}
    assert by_line[2]["bucket"] == "critical"
    assert by_line[2]["category"] == "low-coverage"
    assert by_line[17]["bucket"] == "hotspot"
    assert by_line[17]["category"] == "low-coverage"


def test_bucket_gate_is_the_classic_30_boundary():
    assert audit._bucket(29.999) == "hotspot"
    assert audit._bucket(30.0) == "critical"
    assert audit._bucket(15.0) == "hotspot"


def test_category_dominant_ingredient_boundary():
    assert audit._category(4, 0.0) == "low-coverage"
    assert audit._category(4, 1.0) == "high-complexity"


def test_under_floor_is_count_and_sample_not_full_rows():
    radon_json, coverage_json = _load_fixture()
    rows = audit.normalize(radon_json, coverage_json)
    result = audit.score(rows)

    assert result["under_floor"]["count"] == 3
    assert len(result["under_floor"]["sample"]) <= result["under_floor"]["count"]
    assert len(result["under_floor"]["sample"]) > 0

    assert len(result["ranking"]) == 5
    assert len(result["findings"]) + result["under_floor"]["count"] == len(
        result["ranking"]
    )


def test_under_floor_sample_caps_at_five_not_the_full_count():
    """The fixture has only 3 under-floor rows, too few for the cap to
    bind. Input size and expected sample size are literals on purpose:
    sized off `audit.UNDER_FLOOR_SAMPLE`, the assertion holds for every
    value of the constant."""
    assert audit.UNDER_FLOOR_SAMPLE == 5
    rows = [
        {
            "file": "m.py",
            "name": f"clean_{i}",
            "line": i,
            "complexity": 1,
            "statement_coverage": 100.0,
            "branch_coverage": 100.0,
        }
        for i in range(8)
    ]
    result = audit.score(rows)

    assert result["under_floor"]["count"] == 8
    assert len(result["under_floor"]["sample"]) == 5


def _action_for(complexity, coverage_pct):
    row = {
        "file": "m.py",
        "name": "f",
        "line": 1,
        "complexity": complexity,
        "statement_coverage": coverage_pct,
        "branch_coverage": coverage_pct,
    }
    (finding,) = audit.score([row])["findings"]
    return finding["extra"]["recommendation"]["action"]


def test_a_well_tested_complex_function_is_told_to_simplify():
    assert _action_for(20, 100.0) == "simplify"


def test_a_well_tested_function_over_the_gate_is_still_only_told_to_simplify():
    assert _action_for(40, 100.0) == "simplify"


def test_a_poorly_tested_function_under_the_gate_is_told_to_write_tests():
    assert _action_for(12, 0.0) == "write tests"


def test_a_poorly_tested_function_at_or_over_the_gate_is_told_both():
    assert _action_for(40, 0.0) == "write tests and simplify"
    assert _action_for(30, 0.0) == "write tests and simplify"


def test_findings_carry_a_recommendation_in_extra():
    radon_json, coverage_json = _load_fixture()
    rows = audit.normalize(radon_json, coverage_json)
    result = audit.score(rows)
    by_line = {f["line"]: f for f in result["findings"]}

    inner = by_line[2]
    for field in (
        "complexity",
        "statement_coverage",
        "branch_coverage",
        "coverage",
        "crap",
    ):
        assert field in inner["extra"], field
    assert inner["extra"]["recommendation"] == {
        "action": "write tests",
        "projected_crap": 6.0,
    }

    uncovered_fn = by_line[17]
    assert uncovered_fn["extra"]["recommendation"] == {
        "action": "write tests",
        "projected_crap": 4.0,
    }


def test_gate_suggestions_present_and_correct():
    radon_json, coverage_json = _load_fixture()
    rows = audit.normalize(radon_json, coverage_json)
    result = audit.score(rows)

    assert result["gates"]["classic"] == 30
    assert result["gates"]["above_current_max"] == 33


def test_cli_main_prints_whole_score_result():
    out = subprocess.run(
        [
            sys.executable,
            HERE / "audit.py",
            FIXTURES / "radon.json",
            FIXTURES / "coverage.json",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    result = json.loads(out)
    assert set(result) == {"findings", "under_floor", "gates", "ranking"}
    assert len(result["findings"]) == 2
    assert {row["file"] for row in result["findings"]} == {"sample.py"}
    assert {row["line"] for row in result["findings"]} == {2, 17}


def test_sample_project_known_findings():
    radon_json, coverage_json = _load_fixture()
    result = audit.score(audit.normalize(radon_json, coverage_json))
    assert len(result["findings"]) == 2, result
    assert {row["file"] for row in result["findings"]} == {"sample.py"}, result
    assert {row["line"] for row in result["findings"]} == {2, 17}, result
    for row in result["findings"]:
        assert set(row) == {
            "bucket",
            "file",
            "line",
            "category",
            "summary",
            "failure",
            "extra",
        }, row
