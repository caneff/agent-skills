"""No `common/agy_*.py` status check takes an absent `status` as success (#3026).

`status not in (None, "SUCCESS")` let an answer with no status skip the error
and `QuotaReached` checks (#3016). Refused, outside suites:

- a literal tuple, list or set holding both `None` and `"SUCCESS"`;
- `"SUCCESS"` as the default of `.get("status", ...)` or after `or`;
- a check of `status` for `"SUCCESS"` joined to one for its absence:
  `s is None or s == "SUCCESS"`, `s and s != "SUCCESS"`.
"""

import ast
from pathlib import Path

import pytest
from tracked_scan import tracked

ROOT = Path(__file__).resolve().parent.parent


def is_constant(node, value):
    return isinstance(node, ast.Constant) and node.value == value


def compared_with_success(node):
    return isinstance(node, ast.Compare) and any(
        is_constant(n, "SUCCESS") for n in [node.left, *node.comparators]
    )


def absence_test(node):
    """What `node` tests for being there or not, else None."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        node = node.operand
    if isinstance(node, ast.Compare):
        if not is_constant(node.comparators[0], None):
            return None
        node = node.left
    return ast.unparse(node)


def admits_absent(node):
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(any(is_constant(e, v) for e in node.elts) for v in (None, "SUCCESS"))
    if isinstance(node, ast.Call):
        return (
            ast.unparse(node.func).endswith(".get")
            and len(node.args) == 2
            and is_constant(node.args[0], "status")
            and is_constant(node.args[1], "SUCCESS")
        )
    if not isinstance(node, ast.BoolOp):
        return False
    if isinstance(node.op, ast.Or) and is_constant(node.values[-1], "SUCCESS"):
        return True
    subjects = {
        ast.unparse(side)
        for value in node.values
        if compared_with_success(value)
        for side in [value.left, *value.comparators]
        if not isinstance(side, ast.Constant)
    }
    return any(absence_test(value) in subjects for value in node.values)


def findings(source):
    return sorted({n.lineno for n in ast.walk(ast.parse(source)) if admits_absent(n)})


def test_no_agy_status_check_admits_an_absent_status():
    paths = [
        p
        for raw in tracked(ROOT, "common/agy_*.py")
        if not (p := raw.decode()).endswith("_test.py")
    ]
    assert paths, "git tracks no common/agy_*.py program, so nothing was checked"
    bad = [f"{p}:{line}" for p in paths for line in findings((ROOT / p).read_bytes())]
    assert bad == [], "an absent status is not SUCCESS"


@pytest.mark.parametrize(
    "source",
    [
        'if res.get("status") not in (None, "SUCCESS"): pass\n',
        'ok = status in {"SUCCESS", None}\n',
        'OK = [None, "SUCCESS"]\n',
        'ok = res.get("status", "SUCCESS") == "SUCCESS"\n',
        'ok = (res.get("status") or "SUCCESS") == "SUCCESS"\n',
        'ok = s is None or s == "SUCCESS"\n',
        'ok = not res.get("status") or res.get("status") == "SUCCESS"\n',
        'bad = s is not None and s != "SUCCESS"\n',
        'bad = s and s != "SUCCESS"\n',
    ],
)
def test_a_check_that_admits_absence_is_reported(source):
    assert findings(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        'if res.get("status") != "SUCCESS": pass\n',
        'bad = code != 0 or any(r.get("status") != "SUCCESS" for r in rs)\n',
        'ok = status in ("SUCCESS", "DONE")\n',
        'bad = res is None or res.get("status") != "SUCCESS"\n',
        'x = name or "agy"\n',
    ],
)
def test_a_strict_check_passes(source):
    assert findings(source) == []
