"""Tests for mutation-audit's `plan(repo)` and the counts both parsers stamp."""

from pathlib import Path

import audit


def _tree(root, files):
    for rel in files:
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x = 1\n")


def test_plan_returns_candidates_no_tests_total_and_siblings(tmp_path):
    root = str(tmp_path)
    _tree(
        root,
        ["pkg/widget.py", "pkg/test_widget.py", "pkg/helper.py", "pkg/__init__.py"],
    )
    plan = audit.plan(root)
    assert plan["candidates"] == ["pkg/widget.py"]
    assert plan["no_tests"] == ["pkg/helper.py"]
    assert plan["total"] == 2  # worthy source modules: widget and helper
    assert "pkg/test_widget.py" in plan["siblings"]["pkg/widget.py"]
    assert set(plan["siblings"]) == {"pkg/widget.py"}  # siblings of the candidates only


def test_plan_of_a_repo_with_nothing_testable_is_empty_not_an_error(tmp_path):
    assert audit.plan(str(tmp_path)) == {
        "candidates": [],
        "no_tests": [],
        "total": 0,
        "siblings": {},
    }
