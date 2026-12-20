"""Every gate suite's `GATE_FILES` (#3054) holds the `tests/`-local imports of
its scripts: `gate_fixture.make_repo` copies `SHARED_FILES + GATE_FILES` and
nothing else, so a new `import` in a gate script is a `ModuleNotFoundError` in
every test of that suite until the file is listed.

The checker reads the suites and scripts as text (AST), never imports them."""

import ast
from pathlib import Path

from gate_fixture import SHARED_FILES

TESTS = Path(__file__).resolve().parent


def gate_files(suite):
    """The string tuple a suite assigns to `GATE_FILES`, or None."""
    for node in ast.parse(suite.read_text()).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "GATE_FILES" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    return None


def local_imports(script, tests):
    """Names of `tests/<name>.py` modules `script` imports, at any depth."""
    found = set()
    for node in ast.walk(ast.parse(script.read_text())):
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module.split(".")[0]]
        else:
            continue
        found.update(n for n in names if (tests / f"{n}.py").is_file())
    return found


def missing(suite, root, tests, shared=SHARED_FILES):
    """`(script, import)` pairs the suite's scratch repo would lack."""
    have = set(shared) | set(gate_files(suite))
    out, queue, seen = [], [p for p in sorted(have) if p.endswith(".py")], set()
    while queue:
        rel = queue.pop()
        if rel in seen:
            continue
        seen.add(rel)
        for name in sorted(local_imports(root / rel, tests)):
            dep = f"{tests.relative_to(root).as_posix()}/{name}.py"
            if dep not in have:
                out.append((rel, dep))
            else:
                queue.append(dep)
    return out


def suites():
    return [s for s in sorted(TESTS.glob("*_test.py")) if gate_files(s) is not None]


def test_every_gate_suite_is_found():
    assert len(suites()) >= 4


def test_gate_files_hold_their_local_imports():
    root = TESTS.parent
    bad = [
        f"{s.name}: {script} imports {dep}, not in SHARED_FILES + GATE_FILES"
        for s in suites()
        for script, dep in missing(s, root, TESTS)
    ]
    assert not bad, "\n".join(bad)


def test_an_unlisted_import_is_reported(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "check-x.py").write_text("import helper\n")
    (tests / "helper.py").write_text("")
    (tests / "x_test.py").write_text('GATE_FILES = ("tests/check-x.py",)\n')
    assert missing(tests / "x_test.py", tmp_path, tests, ()) == [
        ("tests/check-x.py", "tests/helper.py")
    ]
    (tests / "x_test.py").write_text(
        'GATE_FILES = ("tests/check-x.py", "tests/helper.py")\n'
    )
    assert missing(tests / "x_test.py", tmp_path, tests, ()) == []
