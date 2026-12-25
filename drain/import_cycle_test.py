"""The eight modules the drain's loop is made of are layered: no two of them import each
other, directly or through another `drain/` module (#3166)."""

import ast
from pathlib import Path

LAYERED = tuple(
    f"drain_{m}"
    for m in ("claims", "spec", "queue", "worker", "work", "host", "merge", "seam")
)


def reached(start):
    """Every `drain/` module `start` imports, directly or through another."""
    here, seen, todo = Path(__file__).parent, set(), [start]
    while todo:
        for node in ast.walk(ast.parse((here / f"{todo.pop()}.py").read_text())):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module]
            else:
                continue
            for name in names:
                if name not in seen and (here / f"{name}.py").exists():
                    seen.add(name)
                    todo.append(name)
    return seen


def test_no_two_of_the_loop_modules_import_each_other():
    reach = {m: reached(m) for m in LAYERED}
    assert [
        (a, b)
        for a in LAYERED
        for b in LAYERED
        if a < b and b in reach[a] and a in reach[b]
    ] == []
