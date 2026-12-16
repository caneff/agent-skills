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

TEMPLATES = Path(__file__).parent / "templates"
PY_REPO_SNIPPET = (
    Path(__file__).parents[1]
    / "setup-python-repo"
    / "templates"
    / "pyproject-snippet.toml"
)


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
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(root),
        "PYTHONPATH": str(root / "src"),
        "COLUMNS": "200",
        "NO_COLOR": "1",
    }
    done = subprocess.run(
        command,
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return done.returncode, done.stdout + done.stderr


def lint(root):
    tool = Path(sys.executable).with_name("lint-imports")
    return run(root, str(tool), "--no-cache")


def test_example_templates_pass_setup_python_repo_ruff(tmp_path):
    """Templates satisfy sibling `/setup-python-repo` ruff check and format."""
    build(tmp_path, tests_dir=False)
    snippet = PY_REPO_SNIPPET.read_text().replace(
        "[project]\n", '[project]\nname = "app"\nversion = "0"\n', 1
    )
    existing = (tmp_path / "pyproject.toml").read_text()
    (tmp_path / "pyproject.toml").write_text(f"{snippet}\n{existing}")
    ruff = str(Path(sys.executable).with_name("ruff"))

    code, output = run(tmp_path, ruff, "check", ".")
    assert code == 0, output
    code, output = run(tmp_path, ruff, "format", "--check", ".")
    assert code == 0, output


def test_runner_ignores_hostile_shell_env(tmp_path, monkeypatch):
    """Inherited `COLUMNS` and `PYTEST_ADDOPTS` never break the test helpers."""
    monkeypatch.setenv("COLUMNS", "30")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nonexistent_filter_xyz")
    test = build(tmp_path, tests_dir=True)

    code, output = run(
        tmp_path, sys.executable, "-m", "pytest", "-p", "no:cacheprovider", str(test)
    )
    assert code == 0, output
    assert "1 passed" in output

    test.write_text(f"{test.read_text()}\nfrom app.example import _impl\n")
    code, output = lint(tmp_path)
    assert code == 1, output
    assert "tests.test_example -> app.example._impl" in output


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
    before = target.read_text() if target.exists() else None

    code, output = lint(tmp_path)
    assert code == 0, output
    assert "1 kept, 0 broken" in output

    target.write_text(f"{before or ''}\nfrom app.example import _impl\n")
    code, output = lint(tmp_path)
    assert code == 1, output
    assert line in output

    if before is None:
        target.unlink()
    else:
        target.write_text(before)
    code, output = lint(tmp_path)
    assert code == 0, output
    assert "1 kept, 0 broken" in output
