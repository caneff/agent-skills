"""The ledger modules take each name from the module that defines it, not
through a module that only imports it (#2782)."""

import ast
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROLLUP = HERE.parent / "docs" / "research" / "tally_review_axes.py"


def test_ledger_modules_take_only_the_rollups_own_names():
    rollup = ast.parse(ROLLUP.read_text())
    reexported = {
        alias.asname or alias.name
        for node in rollup.body
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    taken = {
        (path.name, alias.name)
        for path in HERE.glob("ledger_*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.ImportFrom) and node.module == "tally_review_axes"
        for alias in node.names
    }
    assert taken, "no ledger module imports the rollup: this check reads nothing"
    assert sorted(t for t in taken if t[1] in reexported) == []
