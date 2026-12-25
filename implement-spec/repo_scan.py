# test-only: `tests/bare_assert_helper_test.py` and `tests/unmarked_helper_test.py`

import ast
import warnings


class ClosureError(Exception):
    """A file's imports could not be read."""


def imported_modules(rel, text):
    """The absolute module names a Python file imports, plus `module.name` for each
    `from module import name`, so a submodule import resolves to its own file.
    Relative imports are out of scope. A file that does not parse raises: "cannot
    tell" read as "imports nothing" is a missing edge."""
    try:
        with warnings.catch_warnings():
            # A valid file's escape-sequence warning is not an import answer,
            # and must not reach stderr or, under -W error, fail the run.
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ClosureError(f"cannot read imports of {rel}: {exc}") from exc
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names.append(node.module)
            names.extend(f"{node.module}.{a.name}" for a in node.names)
    return names
