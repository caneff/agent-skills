"""A module a suite imports shows what failed when its `assert` does.

# all.sh: repo-wide (reads every tracked *.py and who imports it)

pytest rewrites the asserts of test files and `conftest.py` only. In any other
module a suite imports, a failed assert with no message is a bare
`AssertionError` (#2771: 14 tests failed that way out of `lmd_fake.py`).

Imports are matched by name, as in `unmarked_helper_test.py`, so two files of one
name share their importers: that errs toward reporting. A module loaded by path
(`importlib`) is not seen. A registration counts only from a `conftest.py` above
every suite that reaches the module; one inside a suite is not read.
"""

import ast
import os
import sys
from pathlib import Path, PurePosixPath

import pytest
from tracked_scan import in_fixtures, module_names, seed_repo, tracked

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "implement-spec"))
from repo_scan import ClosureError, imported_modules


def rewritten(path):
    """Whether pytest rewrites the file at `path` itself: a `conftest.py`, or a name
    matching its default `python_files`."""
    name = PurePosixPath(path).name
    return (
        name == "conftest.py" or name.startswith("test_") or name.endswith("_test.py")
    )


def relative_imports(path, source):
    """The modules the file at `path` imports relatively, named from the repo root.
    `imported_modules` reads absolute imports only."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.level:
            parts = list(PurePosixPath(path).parts[: -node.level])
            parts += node.module.split(".") if node.module else []
            names += [".".join([*parts, alias.name]) for alias in node.names]
            names.append(".".join(parts))
    return names


def registered(source):
    """The module names `source` passes to `register_assert_rewrite`."""
    return {
        arg.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).endswith("register_assert_rewrite")
        for arg in node.args
        if isinstance(arg, ast.Constant)
    }


def offenders(root):
    """`path:line` for each assert with no message, in a module a suite imports
    directly or through other modules and pytest will not rewrite. A file that
    does not parse raises, unless it is a fixture."""
    paths = [p for p in map(os.fsdecode, tracked(root, "*.py")) if not in_fixtures(p)]
    sources = {p: Path(root, p).read_text(encoding="utf-8") for p in paths}
    importers = {}
    for path, source in sources.items():
        for module in imported_modules(path, source) + relative_imports(path, source):
            importers.setdefault(module, set()).add(path)
    users = {
        p: set().union(*(importers.get(n, ()) for n in module_names(p))) for p in paths
    }
    # The suites that reach each module, grown until nothing changes.
    reach = {p: {p} if rewritten(p) else set() for p in paths}
    grew = True
    while grew:
        grew = False
        for p in paths:
            more = set().union(*(reach[u] for u in users[p])) - reach[p]
            if more:
                reach[p] |= more
                grew = True
    conftests = {
        PurePosixPath(p).parent: registered(sources[p])
        for p in paths
        if PurePosixPath(p).name == "conftest.py"
    }

    def is_registered(path):
        # A registered package covers its submodules, as pytest reads it.
        covering = {
            ".".join(parts[:end])
            for parts in (name.split(".") for name in module_names(path))
            for end in range(1, len(parts) + 1)
        }
        return all(
            any(
                conftests.get(above, set()) & covering
                for above in PurePosixPath(suite).parents
            )
            for suite in reach[path]
        )

    return [
        f"{path}:{node.lineno}"
        for path in paths
        if reach[path] and not rewritten(path) and not is_registered(path)
        for node in ast.walk(ast.parse(sources[path]))
        if isinstance(node, ast.Assert) and node.msg is None
    ]


BARE = "def check(x):\n    assert x\n"
USE = "import stubs\n"
REGISTER = "import pytest\npytest.register_assert_rewrite('stubs')\n"


@pytest.mark.parametrize(
    "files, expected",
    [
        ({"a/stubs.py": BARE, "a/x_test.py": USE}, ["a/stubs.py:2"]),
        ({"a/stubs.py": BARE, "a/test_x.py": USE}, ["a/stubs.py:2"]),
        ({"a/stubs.py": BARE, "a/conftest.py": USE}, ["a/stubs.py:2"]),
        ({"a/stubs.py": "assert 1\n", "a/x_test.py": USE}, ["a/stubs.py:1"]),
        # reached through a module that is not a suite
        (
            {"a/stubs.py": BARE, "a/mid.py": USE, "a/x_test.py": "import mid\n"},
            ["a/stubs.py:2"],
        ),
        # the chain's far end sorts first, so one pass over the files does not reach it
        (
            {
                "a/aaa.py": BARE,
                "a/zzz.py": "import aaa\n",
                "a/x_test.py": "import zzz\n",
            },
            ["a/aaa.py:2"],
        ),
        ({"a/stubs.py": "assert 1, 'why'\n", "a/x_test.py": USE}, []),
        ({"a/stubs.py": BARE}, []),
        ({"a/stubs.py": BARE, "a/use.py": USE}, []),
        # pytest rewrites these itself
        ({"a/stubs_test.py": BARE, "a/x_test.py": "import stubs_test\n"}, []),
        ({"a/fixtures/stubs.py": BARE, "a/x_test.py": USE}, []),
        ({"a/stubs.py": BARE, "a/conftest.py": REGISTER, "a/x_test.py": USE}, []),
        ({"a/stubs.py": BARE, "conftest.py": REGISTER, "a/x_test.py": USE}, []),
        # a conftest that one of the importing suites never loads
        (
            {
                "a/stubs.py": BARE,
                "a/conftest.py": REGISTER,
                "a/x_test.py": USE,
                "b/y_test.py": USE,
            },
            ["a/stubs.py:2"],
        ),
        # a registered package covers its submodules
        (
            {
                "a/stubs.py": BARE,
                "conftest.py": REGISTER.replace("'stubs'", "'a'"),
                "x_test.py": "from a import stubs\n",
            },
            [],
        ),
        (
            {"a/stubs.py": BARE, "a/x_test.py": "from . import stubs\n"},
            ["a/stubs.py:2"],
        ),
        (
            {"a/stubs.py": BARE, "a/x_test.py": "from .stubs import check\n"},
            ["a/stubs.py:2"],
        ),
        (
            {"a/stubs.py": BARE, "a/b/x_test.py": "from .. import stubs\n"},
            ["a/stubs.py:2"],
        ),
        # another module's registration
        (
            {
                "a/stubs.py": BARE,
                "a/conftest.py": REGISTER.replace("'stubs'", "'other'"),
                "a/x_test.py": USE,
            },
            ["a/stubs.py:2"],
        ),
    ],
)
def test_which_asserts_are_reported(tmp_path, files, expected):
    assert offenders(seed_repo(tmp_path, files)) == expected


def test_a_file_that_does_not_parse_raises(tmp_path):
    with pytest.raises(ClosureError, match=r"a/broken\.py"):
        offenders(seed_repo(tmp_path, {"a/broken.py": "def (\n"}))


def test_every_assert_a_suite_can_trip_says_what_failed():
    assert offenders(ROOT) == [], (
        "a suite imports these and pytest will not rewrite them: give each assert a "
        "message, or call `pytest.register_assert_rewrite('<module>')` in a "
        "`conftest.py` above every suite that imports it"
    )
