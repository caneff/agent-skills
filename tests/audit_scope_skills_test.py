"""The scope-taking audit skills put the folder in the command, run elsewhere.

`docstring-coverage`, `error-handling` and `mechanism-audit` once read
`${ARGUMENTS:-.}` in a shell, which never has it, so a folder the user named
was ignored and the current one was scanned (#3270). Each test takes the
command line out of the skill's own SKILL.md, puts a folder other than the
working directory in for `<scope>`, runs it from the working directory, and
checks the rows name a file of that folder only.
"""

import ast
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUFF = str(Path(sys.executable).parent / "ruff")
SKILLS = ["docstring-coverage", "error-handling", "mechanism-audit"]


def _skill_text(skill):
    return (ROOT / skill / "SKILL.md").read_text(encoding="utf-8")


def _command(skill, needle):
    """The one SKILL.md shell line holding `needle` and `<scope>`, its script
    path pointed at this checkout and its ruff at the one running the tests."""
    lines = [
        ln.strip()
        for ln in _skill_text(skill).splitlines()
        if needle in ln and "<scope>" in ln
    ]
    assert len(lines) == 1, lines
    line = lines[0].replace(f"~/.agents/skills/{skill}", str(ROOT / skill))
    return line.replace("~/.agents/skills/.venv/bin/ruff", RUFF).split(" > ")[0]


def _run(line, scope, cwd):
    argv = shlex.split(line.replace("<scope>", str(scope)))
    env = {**os.environ, "RUFF_BIN": RUFF}
    return subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True, check=False, env=env
    )


@pytest.fixture
def folders(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "elsewhere_mod.py").write_text("def public():\n    pass\n")
    (target / "AGENTS.md").write_text("# n\n\nAlways run the gate first.\n")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / "here_mod.py").write_text("def public_here():\n    pass\n")
    return target, cwd


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_text_has_no_shell_variable_scope(skill):
    """The shell has no `ARGUMENTS`, and a variable set in one Bash call is
    empty in the next: the scope is written into each command."""
    text = _skill_text(skill)
    assert "${ARGUMENTS" not in text
    assert "$scope" not in text
    assert 'scope="' not in text


def test_docstring_coverage_scans_the_named_folder(folders):
    target, cwd = folders
    line = _command("docstring-coverage", "ruff check --select D100")
    done = _run(line, target, cwd)
    assert done.returncode in (0, 1), done.stderr
    assert "elsewhere_mod.py" in done.stdout
    assert "here_mod.py" not in done.stdout.replace("elsewhere_mod.py", "")


def test_error_handling_scans_the_named_folder(folders):
    target, cwd = folders
    (target / "elsewhere_mod.py").write_text(
        "try:\n    1\nexcept Exception:\n    pass\n"
    )
    (cwd / "here_mod.py").write_text("try:\n    1\nexcept Exception:\n    pass\n")
    done = _run(_command("error-handling", "audit.py --run"), target, cwd)
    assert done.returncode == 0, done.stderr
    assert "elsewhere_mod.py" in done.stdout
    assert "here_mod.py" not in done.stdout.replace("elsewhere_mod.py", "")


def test_mechanism_audit_scans_the_named_folder(folders):
    target, cwd = folders
    (cwd / "AGENTS.md").write_text("# a\n\nNever commit here.\n")
    done = _run(_command("mechanism-audit", "audit.py candidates"), target, cwd)
    assert done.returncode == 0, done.stderr
    assert "Always run the gate first" in done.stdout
    assert "Never commit here" not in done.stdout


def _tracked(*patterns):
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", *patterns],
        capture_output=True,
        text=True,
        check=True,
    )
    return listed.stdout.splitlines()


def _imported(path):
    for node in ast.walk(ast.parse((ROOT / path).read_text())):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_no_audit_skill_imports_from_the_test_tree():
    """An audit runs against any repo, so it cannot lean on this repo's test helpers."""
    test_modules = {Path(p).stem for p in _tracked("tests/*.py")}
    audits = {p.split("/")[0] for p in _tracked("*/audit.py", "*/*_audit.py")}
    assert "error-handling" in audits, audits
    bad = [
        (path, name)
        for path in _tracked(*[f"{a}/*.py" for a in audits - {"tests"}])
        if not path.endswith("_test.py")
        for name in _imported(path)
        if name in test_modules
    ]
    assert bad == []
