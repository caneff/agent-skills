"""Every gate suite's `GATE_FILES` (#3054) holds the repo-local imports of its
scripts: `gate_fixture.make_repo` copies `SHARED_FILES + GATE_FILES` and
nothing else, so a new `import` in a gate script is a `ModuleNotFoundError` in
every test of that suite until the file is listed.

A repo-local import is a module that is a `.py` file in `tests/`,
`all-audits/harness/` or `common/`, the directories the gate scripts put on
`sys.path`. A suite is any `*_test.py` that imports `make_repo` from
`gate_fixture`; one with no `GATE_FILES` literal fails the check rather than
being skipped. Imports are read by `suite-edges.py`'s own reader, as text."""

import ast
import importlib.util
from pathlib import Path

from gate_fixture import SHARED_FILES

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
SEARCH = ("tests", "all-audits/harness", "common")


def _suite_edges():
    spec = importlib.util.spec_from_file_location(
        "suite_edges", TESTS / "suite-edges.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


imported_modules = _suite_edges().imported_modules


def uses_make_repo(suite):
    return any(
        isinstance(n, ast.ImportFrom)
        and n.module == "gate_fixture"
        and any(a.name == "make_repo" for a in n.names)
        for n in ast.walk(ast.parse(suite.read_text()))
    )


def gate_files(suite):
    """The string tuple a suite assigns to `GATE_FILES`, or None."""
    for node in ast.parse(suite.read_text()).body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == "GATE_FILES" for t in targets):
            return ast.literal_eval(value)
    return None


def local_imports(script, root, search=SEARCH):
    """Root-relative paths of the repo-local modules `script` imports."""
    names = imported_modules(script.read_text()) or set()
    return {
        f"{d}/{n}.py" for n in names for d in search if (root / d / f"{n}.py").is_file()
    }


def missing(suite, root, shared=SHARED_FILES, search=SEARCH):
    """`(script, import)` pairs the suite's scratch repo would lack."""
    have = set(shared) | set(gate_files(suite))
    out, queue, seen = [], sorted(p for p in have if p.endswith(".py")), set()
    while queue:
        rel = queue.pop()
        if rel in seen:
            continue
        seen.add(rel)
        for dep in sorted(local_imports(root / rel, root, search)):
            if dep not in have:
                out.append((rel, dep))
            else:
                queue.append(dep)
    return out


def suites():
    return [s for s in sorted(TESTS.glob("*_test.py")) if uses_make_repo(s)]


def test_every_suite_declares_gate_files():
    bad = [s.name for s in suites() if gate_files(s) is None]
    assert not bad, f"no `GATE_FILES = (...)` literal in: {bad}"


def test_the_known_gate_suites_are_found():
    found = {s.name for s in suites()}
    assert {"check_ruff_test.py", "check_errexit_tail_test.py"} <= found


def test_gate_files_hold_their_local_imports():
    bad = [
        f"{s.name}: {script} imports {dep}, not in SHARED_FILES + GATE_FILES"
        for s in suites()
        for script, dep in missing(s, ROOT)
    ]
    assert not bad, "\n".join(bad)


def plant(tmp_path, scripts, gate):
    """A scratch repo: `scripts` {path: text}, one suite listing `gate`."""
    for rel, text in scripts.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    suite = tmp_path / "x_test.py"
    suite.write_text(f"GATE_FILES: tuple = {tuple(gate)!r}\n")
    return suite


def run_missing(suite, root):
    return missing(suite, root, (), SEARCH)


def test_plain_import_is_reported_until_listed(tmp_path):
    scripts = {"tests/check-x.py": "import helper\n", "tests/helper.py": ""}
    suite = plant(tmp_path, scripts, ["tests/check-x.py"])
    assert run_missing(suite, tmp_path) == [("tests/check-x.py", "tests/helper.py")]
    suite = plant(tmp_path, scripts, ["tests/check-x.py", "tests/helper.py"])
    assert run_missing(suite, tmp_path) == []


def test_from_import_is_reported(tmp_path):
    scripts = {"tests/check-x.py": "from helper import f\n", "tests/helper.py": ""}
    suite = plant(tmp_path, scripts, ["tests/check-x.py"])
    assert run_missing(suite, tmp_path) == [("tests/check-x.py", "tests/helper.py")]


def test_import_inside_a_function_is_reported(tmp_path):
    scripts = {
        "tests/check-x.py": "def f():\n    try:\n        import helper\n    except ImportError:\n        pass\n",
        "tests/helper.py": "",
    }
    suite = plant(tmp_path, scripts, ["tests/check-x.py"])
    assert run_missing(suite, tmp_path) == [("tests/check-x.py", "tests/helper.py")]


def test_a_listed_helpers_own_import_is_reported(tmp_path):
    scripts = {
        "tests/check-x.py": "import helper\n",
        "tests/helper.py": "import deep\n",
        "tests/deep.py": "",
    }
    suite = plant(tmp_path, scripts, ["tests/check-x.py", "tests/helper.py"])
    assert run_missing(suite, tmp_path) == [("tests/helper.py", "tests/deep.py")]


def test_an_import_from_common_is_reported(tmp_path):
    scripts = {"tests/check-x.py": "import shared\n", "common/shared.py": ""}
    suite = plant(tmp_path, scripts, ["tests/check-x.py"])
    assert run_missing(suite, tmp_path) == [("tests/check-x.py", "common/shared.py")]


def test_a_suite_without_gate_files_reads_as_none(tmp_path):
    suite = tmp_path / "y_test.py"
    suite.write_text("from gate_fixture import make_repo\nFILES = ()\n")
    assert uses_make_repo(suite) and gate_files(suite) is None
