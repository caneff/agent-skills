"""A test that takes a `sys.path` entry off put one on (#2947).

# all.sh: repo-wide (reads every tracked *_test.py and conftest.py)

With the `insert` gone, a `finally: sys.path.pop(0)` removes pytest's own entry
for the suite's folder and the suite stays green (#2848). So a function that
calls `sys.path.pop` or `sys.path.remove` also calls `sys.path.insert` or
`sys.path.append`; code outside any function counts as one function.
"""

import ast
import os
from pathlib import Path

import pytest
from tracked_scan import seed_repo, tracked

ROOT = str(Path(__file__).resolve().parent.parent)
TAKES = {"sys.path.pop", "sys.path.remove"}
PUTS = {"sys.path.insert", "sys.path.append"}
SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)


def own_nodes(scope):
    """The nodes of `scope`, not those of a function defined in it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        if not isinstance(node, SCOPES):
            yield node
            stack.extend(ast.iter_child_nodes(node))


def unpaired(source):
    """The line of each take in `source` whose function never puts."""
    found = []
    for scope in ast.walk(ast.parse(source)):
        if isinstance(scope, SCOPES):
            calls = [
                (ast.unparse(n.func), n.lineno)
                for n in own_nodes(scope)
                if isinstance(n, ast.Call)
            ]
            if not PUTS & {name for name, _ in calls}:
                found += [line for name, line in calls if name in TAKES]
    return sorted(found)


def offenders(root):
    """`path:line` for each unpaired take in a tracked suite or `conftest.py`."""
    paths = [os.fsdecode(raw) for raw in tracked(root, "*.py")]
    return [
        f"{path}:{line}"
        for path in paths
        if path.endswith("_test.py") or path.rsplit("/", 1)[-1] == "conftest.py"
        for line in unpaired(Path(root, path).read_bytes())
    ]


def test_no_suite_pops_a_path_it_never_put():
    assert offenders(ROOT) == [], (
        "these take a `sys.path` entry off with no `insert` or `append` in the "
        "same function, so they remove someone else's"
    )


@pytest.mark.parametrize(
    "source, lines",
    [
        (
            "def t():\n    try:\n        pass\n    finally:\n        sys.path.pop(0)\n",
            [5],
        ),
        ("def t():\n    sys.path.remove('a')\n", [2]),
        ("sys.path.pop()\n", [1]),
        ("def t():\n    sys.path.insert(0, 'a')\n    sys.path.pop(0)\n", []),
        ("def t():\n    sys.path.append('a')\n    sys.path.remove('a')\n", []),
        (
            "def a():\n    sys.path.insert(0, 'a')\n\ndef b():\n    sys.path.pop(0)\n",
            [5],
        ),
        ("sys.path.insert(0, 'a')\n\ndef b():\n    sys.path.pop(0)\n", [4]),
        (
            "def a():\n    sys.path.insert(0, 'a')\n    def b():\n        sys.path.pop(0)\n",
            [4],
        ),
        ("def t():\n    s = 'sys.path.pop(0)'\n    other.pop(0)\n", []),
    ],
)
def test_which_takes_are_reported(source, lines):
    assert unpaired(source) == lines


def test_only_suites_and_conftests_are_read(tmp_path):
    bad = "sys.path.pop(0)\n"
    root = seed_repo(
        tmp_path, {"a/x_test.py": bad, "b/conftest.py": bad, "c/x.py": bad}
    )
    assert offenders(root) == ["a/x_test.py:1", "b/conftest.py:1"]
