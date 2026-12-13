# all.sh: repo-wide (reads every audit's code)
"""No audit fetches a tool at run time (#2214): every audit module runs the
copy this repo's lockfiles install."""

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "all-audits"))
from audits_data import AUDITS

# `uvx x`, `npx -p x` written as one shell string.
_SHELL = re.compile(r"^\s*(?:uvx\b|npx\b[^\n]*\s(?:-p|--package)\b)")
# The same in a JavaScript or shell source line: as a command, or as a quoted
# program name handed to a spawn call.
_SOURCE = re.compile(
    r"""(?:^|[;&|(]\s*)uvx\s|['"`]uvx['"`]|\bnpx\b[^\n]*(?:\s|['"`])(?:-p|--package)\b"""
)


def _python_fetches(source):
    """The lines of `source` building a command that starts with `uvx`, or
    with `npx` and a package to fetch: a list or tuple of words, or one
    string. A name merely mentioning a tool is not a command."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            words = [
                e.value if isinstance(e, ast.Constant) else None for e in node.elts
            ]
            if words[0] == "uvx" or (
                words[0] == "npx" and {"-p", "--package"} & set(words[1:])
            ):
                found.append(node.lineno)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _SHELL.match(node.value)
        ):
            found.append(node.lineno)
    return sorted(set(found))


def _source_fetches(source):
    return [
        n
        for n, line in enumerate(source.splitlines(), 1)
        if not line.lstrip().startswith(("#", "//", "*")) and _SOURCE.search(line)
    ]


# ci-downloads' scanner names `uvx` because it looks for it in other people's
# scripts. It starts no process, which the test below holds it to.
_READS_COMMANDS = "ci-downloads/shellscan.py"


def test_the_exempt_scanner_starts_no_process():
    source = (ROOT / _READS_COMMANDS).read_text(encoding="utf-8")
    imported = {
        alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert imported == {"re", "Path"}, imported


def _audit_modules():
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\0")
    dirs = {a["name"] for a in AUDITS} | {"all-audits", "mutation-audit"}
    return [
        f
        for f in tracked
        if f.split("/")[0] in dirs
        and f.endswith((".py", ".mjs", ".js", ".sh"))
        and not re.search(r"(?:_test\.py|\.test\.\w+)$", f)
        and "fixtures" not in f.split("/")
        and f != _READS_COMMANDS
    ]


def test_no_audit_module_builds_a_fetching_command():
    modules = _audit_modules()
    assert {"mutation-audit/audit.py", "error-handling/audit.py"} <= set(modules)
    found = []
    for rel in modules:
        source = (ROOT / rel).read_text(encoding="utf-8")
        scan = _python_fetches if rel.endswith(".py") else _source_fetches
        found += [f"{rel}:{n}" for n in scan(source)]
    assert not found, found


def test_no_skill_tells_a_session_to_fetch_a_pinned_tool():
    """ruff, bandit, mutmut, pytest and Stryker, which this repo pins for the
    audits, are never run through `uvx` or `npx -p` by a skill's own recipe
    either."""
    pinned = re.compile(
        r"\buvx\s+(?:--with\s+\S+\s+)?(?:ruff|bandit|mutmut|pytest)\b"
        r"|\bnpx\b.*@stryker-mutator/"
    )
    skills = sorted(ROOT.glob("*/SKILL.md"))
    assert len(skills) > 20, skills
    found = [
        f"{p.relative_to(ROOT)}:{n}"
        for p in skills
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if pinned.search(line)
    ]
    assert not found, found


@pytest.mark.parametrize(
    "source",
    [
        'run(["uvx", "ruff", "check"])',
        'args = ["npx", "-y", "-p", pkg]',
        'subprocess.run("uvx bandit -r .", shell=True)',
        'os.system("npx --yes --package x y")',
    ],
)
def test_each_fetching_python_command_is_seen(source):
    assert _python_fetches(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        'return "npx", words[1:]',
        'WRAPPERS = ("npx", "bunx")',
        '"""Runs without uvx."""',
        'run(["npx", "--no-install", "x"])',
    ],
)
def test_naming_a_tool_is_not_a_fetch(source):
    assert _python_fetches(source) == []


@pytest.mark.parametrize(
    "source",
    ["uvx ruff check .", 'spawn("uvx", args)', 'spawnSync("npx", ["-p", pkg])'],
)
def test_each_fetching_script_line_is_seen(source):
    assert _source_fetches(source) == [1]
