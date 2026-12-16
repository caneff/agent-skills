"""The setup-python-deep-modules templates, laid into a fresh repo (#2447).

The skill tells a model to copy these files; this copies them and runs the
result: the example's own test passes, `lint-imports` passes, fails on each
deliberate private import, and passes again once it is gone.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).parents[1] / "setup-python-deep-modules" / "templates"


def fill(name):
    return (TEMPLATES / name).read_text().replace("<pkg>", "app")


def build(root, tests_dir):
    """A src-layout repo with a `tests/` tree, or with tests beside the code."""
    package = root / "src" / "app"
    example = package / "example"
    example.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    for name in ("__init__.py", "_impl.py"):
        (example / name).write_text(fill(f"example/{name}"))
    config = fill("importlinter.toml")
    if tests_dir:
        test = root / "tests" / "test_example.py"
        test.parent.mkdir()
    else:
        config = config.replace(', "tests"', "")
        test = package / "example_test.py"
    test.write_text(fill("example_test.py.tmpl"))
    (root / "pyproject.toml").write_text(config)
    return test


def run(root, *command):
    done = subprocess.run(
        command,
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return done.returncode, done.stdout + done.stderr


def lint(root):
    tool = Path(sys.executable).with_name("lint-imports")
    return run(root, str(tool), "--no-cache")


@pytest.mark.parametrize("tests_dir", [True, False], ids=["tests-dir", "beside"])
def test_the_example_passes_its_own_test(tmp_path, tests_dir):
    test = build(tmp_path, tests_dir)
    code, output = run(
        tmp_path, sys.executable, "-m", "pytest", "-p", "no:cacheprovider", str(test)
    )
    assert code == 0, output
    assert "1 passed" in output


@pytest.mark.parametrize(
    "tests_dir, importer, line",
    [
        (True, "src/app/outside.py", "app.outside -> app.example._impl"),
        (True, "tests/test_example.py", "tests.test_example -> app.example._impl"),
        (False, "src/app/outside.py", "app.outside -> app.example._impl"),
        (False, "src/app/example_test.py", "app.example_test -> app.example._impl"),
    ],
    ids=["outside", "test", "beside-outside", "beside-test"],
)
def test_pass_fail_pass(tmp_path, tests_dir, importer, line):
    build(tmp_path, tests_dir)
    target = tmp_path / importer
    before = target.read_text() if target.exists() else ""

    code, output = lint(tmp_path)
    assert code == 0, output
    assert "1 kept, 0 broken" in output

    target.write_text(f"{before}\nfrom app.example import _impl\n")
    code, output = lint(tmp_path)
    assert code == 1, output
    assert line in output

    target.write_text(before)
    code, output = lint(tmp_path)
    assert code == 0, output
