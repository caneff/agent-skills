"""Helpers shared by test-audit's pytest suites."""
# test-only: the test-audit suites' shared helpers

import ast
import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from audit import main
from audit_smells import walk_test_functions


def func_from(src):
    return next(walk_test_functions(ast.parse(src)))


def main_stderr(argv):
    """`main`'s exit status paired with what it wrote to stderr, its report
    swallowed. The gate reports its suppressed-fixtures count on stderr."""
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, err.getvalue()


def quiet_main(argv):
    return main_stderr(argv)[0]
