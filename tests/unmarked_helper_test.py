"""A Python helper that only suites import carries the `# test-only:` line.

# all.sh: repo-wide (reads every tracked *.py and who imports it)

Without the line `tracked_scan.is_suite_code` reads the helper as production: the
suite scanners skip it and the file-size check gives it the source recipe (#2682).
"""

import ast
import os
import sys
from pathlib import Path

import pytest
from tracked_scan import in_fixtures, is_suite_code, seed_repo, tracked

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "implement-spec"))
from repo_scan import ClosureError, imported_modules

MARKED = "# test-only: a suite's\n"


def is_program(source):
    """Whether the file is run as well as imported: a shebang, or a top-level
    `if __name__ == "__main__":` guard. A CLI that only its suite imports is still production."""
    return source.startswith("#!") or any(
        isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'"
        for node in ast.parse(source).body
    )


def module_names(path):
    """Every name an import may give the file at `path`: `a/b.py` is `b` and `a.b`."""
    parts = path.removesuffix(".py").removesuffix("/__init__").split("/")
    return [".".join(parts[i:]) for i in range(len(parts))]


def unmarked(root):
    """The tracked helpers under `root` that suites import and nothing else does,
    with no marker. A plain import is matched by the module's own name and a
    dotted one by its trailing path, whatever `sys.path` reaches it, so two
    files of one name share their importers: that errs toward not reporting.
    A helper loaded by path (`importlib`) is not seen. A file that does not parse
    raises, unless it is a fixture."""
    paths = [os.fsdecode(raw) for raw in tracked(root, "*.py")]
    importers, sources = {}, {}
    for path in paths:
        sources[path] = Path(root, path).read_text(encoding="utf-8")
        try:
            modules = imported_modules(path, sources[path])
        except ClosureError:
            if in_fixtures(path):
                continue
            raise
        for module in modules:
            importers.setdefault(module, set()).add(path)
    suite = {p for p in paths if is_suite_code(root, p)}
    found = set()
    # A helper's own helper is suite-only too, once the first one is.
    while more := {
        p
        for p in paths
        if p not in suite | found
        and not in_fixtures(p)
        and (
            users := set().union(*(importers.get(n, ()) for n in module_names(p))) - {p}
        )
        and users <= suite | found
        and not is_program(sources[p])
    }:
        found |= more
    return sorted(found)


def test_every_helper_only_suites_import_is_marked():
    assert unmarked(ROOT) == [], (
        "only suites import these: add a `# test-only: <whose helper>` line to each, "
        "or a shebang or `__main__` guard to one that is also run as a program"
    )


@pytest.mark.parametrize(
    "files, expected",
    [
        ({"a/stubs.py": "", "a/x_test.py": "import stubs\n"}, ["a/stubs.py"]),
        ({"a/stubs.py": "", "a/x_test.py": "from stubs import y\n"}, ["a/stubs.py"]),
        ({"a/stubs.py": "", "a/conftest.py": "import stubs\n"}, ["a/stubs.py"]),
        (
            {"a/stubs.py": "", "b/x_test.py": "from a import stubs\n"},
            ["a/stubs.py"],
        ),
        (
            {"a/stubs.py": "", "a/mark.py": MARKED + "import stubs\n"},
            ["a/stubs.py"],
        ),
        (
            {
                "a/deep.py": "",
                "a/stubs.py": "import deep\n",
                "a/x_test.py": "import stubs\n",
            },
            ["a/deep.py", "a/stubs.py"],
        ),
        ({"a/stubs.py": MARKED, "a/x_test.py": "import stubs\n"}, []),
        (
            {"a/lib.py": "", "a/x_test.py": "import lib\n", "b/use.py": "import lib\n"},
            [],
        ),
        ({"a/cli.py": "#!/usr/bin/env python3\n", "a/x_test.py": "import cli\n"}, []),
        (
            {
                "a/cli.py": "if __name__ == '__main__':\n    pass\n",
                "a/x_test.py": "import cli\n",
            },
            [],
        ),
        ({"a/lib.py": "import lib\n"}, []),
        ({"a/util.py": "", "b/x_test.py": "from c import util\n"}, []),
        (
            {
                "a/stubs.py": "if __name__ != '__main__':\n    pass\n",
                "a/x_test.py": "import stubs\n",
            },
            ["a/stubs.py"],
        ),
        (
            {"a/stubs.py": "import stubs\n", "a/x_test.py": "import stubs\n"},
            ["a/stubs.py"],
        ),
        ({"a/fixtures/s.py": "", "a/x_test.py": "import s\n"}, []),
    ],
)
def test_which_helpers_are_reported(tmp_path, files, expected):
    assert unmarked(seed_repo(tmp_path, files)) == expected


def test_a_file_that_does_not_parse_raises_unless_it_is_a_fixture(tmp_path):
    broken = seed_repo(tmp_path, {"a/broken.py": "def (\n"})
    with pytest.raises(ClosureError, match=r"a/broken\.py"):
        unmarked(broken)


def test_a_broken_fixture_is_skipped(tmp_path):
    assert unmarked(seed_repo(tmp_path, {"a/fixtures/broken.py": "def (\n"})) == []
