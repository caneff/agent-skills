"""The gate a repo declares in its `## End-to-end seam` section (AGENTS.md):
the scripts its `Seam`, `Narrowed` and `Slice` commands run, and the test
files by name. `gatefiles.is_gate` knows only the folders a gate usually sits
in; a repo whose gate is `node run-tests.mjs` has none of them (#3225)."""

import json
import re
import sys
from collections import namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The reader every audit shares; appended, since `implement/` has an
# `audit.py` of its own.
sys.path.append(str(HERE.parent / "implement"))
import argvscan
import gatefiles
import seam_declaration
import shellscan

# `declared`: the repo has a seam section; `files`: what to read; `unread`:
# what the section names that could not be read, one sentence each.
Seam = namedtuple("Seam", "declared files unread")
INTERPRETERS = {"node", "python", "python3", "bash", "sh", "zsh", "tsx", "bun", "deno"}
INLINE = {"-c", "-e", "-p", "-m", "--eval", "--print"}
PACKAGE_RUNNERS = {"npm", "pnpm", "yarn", "bun"}
# Commands that name no script file of the repo's own.
TOOLS = {
    "pytest", "cargo", "go", "jest", "vitest", "mocha", "tsc", "eslint", "ruff",
    "mypy", "cd", "echo", "true", "false", "exit", "export", "set", "test", "[",
    "printf", "git",
}  # fmt: skip
READABLE = argvscan.CODE_SUFFIXES | {".sh", ".bash"}
DEPTH = 4


def read(repo):
    """The `Seam` of `repo`, never a guess: a section that cannot be read or
    names no command is `declared` with an `unread` line."""
    repo = Path(repo)
    keys, why = seam_declaration.section_keys(repo)
    if keys is None:
        # No AGENTS.md at all, or none with a seam section: nothing declared.
        # One that exists but cannot be read is not "nothing".
        if (repo / "AGENTS.md").exists() and "no `## End-to-end seam`" not in why:
            return Seam(True, [], [f"AGENTS.md: {why}"])
        return Seam(False, [], [])
    files, unread = set(), []
    commands = [
        seam_declaration.command_of(keys[k])
        for k in ("seam", "narrowed", "slice")
        if k in keys
    ]
    commands = [c for c in commands if c]
    if not commands:
        unread.append("AGENTS.md § End-to-end seam: no `Seam` or `Narrowed` command")
    for command in commands:
        _command(repo, command, 0, files, unread)
    files |= set(gatefiles.walk(repo, gatefiles.is_test_file))
    return Seam(True, sorted(files), list(dict.fromkeys(unread)))


def _command(repo, text, depth, files, unread):
    for pipeline in shellscan.pipelines(text):
        for words, _ in pipeline:
            _words(repo, [str(w) for w in words], depth, files, unread)


def _words(repo, words, depth, files, unread):
    while words and (
        re.match(r"[A-Za-z_]\w*\+?=", words[0]) or words[0] in shellscan.KEYWORDS
    ):
        words = words[1:]
    if not words:
        return
    name = Path(words[0]).name
    if name == "env":
        _words(repo, words[1:], depth, files, unread)
        return
    if name == "uv" and words[1:2] == ["run"]:
        rest = words[2:]
        shellscan._skip_flags(rest, shellscan.VALUE_FLAGS)
        _words(repo, rest, depth, files, unread)
        return
    operands = [w for w in words[1:] if not w.startswith("-")]
    if name in PACKAGE_RUNNERS and operands[:1] in (
        ["run"],
        ["run-script"],
        ["test"],
        ["t"],
    ):
        script = "test" if operands[0] in ("test", "t") else (operands[1:2] or [""])[0]
        _package_script(repo, name, script, depth, files, unread)
        return
    if name in PACKAGE_RUNNERS:
        return  # npm ci, npm install: no script to read
    if name in INTERPRETERS:
        if INLINE & set(words[1:]):
            return  # inline code or a module: no file named
        _file(repo, operands[:1], f"`{name}` names no script", files, unread)
        return
    if "/" in words[0]:
        _file(repo, [words[0]], "", files, unread)
        return
    if name in TOOLS:
        return
    unread.append(f"`{name}`: a command of the seam that names no script file")


def _package_script(repo, runner, script, depth, files, unread):
    label = f"`{runner} run {script}`" if script != "test" else f"`{runner} test`"
    if depth >= DEPTH:
        unread.append(f"{label}: scripts nest deeper than {DEPTH}")
        return
    manifest = repo / "package.json"
    try:
        scripts = json.loads(manifest.read_text(encoding="utf-8")).get("scripts")
        if not isinstance(scripts, dict):
            raise ValueError("no `scripts` object")
    except (OSError, ValueError) as e:
        unread.append(
            f"{label}: package.json not read ({' '.join(str(e).split())[:80]})"
        )
        return
    names = [n for n in (f"pre{script}", script, f"post{script}") if n in scripts]
    if script not in scripts:
        unread.append(f"{label}: no such script in package.json")
    for n in names:
        if isinstance(scripts[n], str):
            _command(repo, scripts[n], depth + 1, files, unread)


def _file(repo, operands, why, files, unread):
    if not operands:
        unread.append(why or "a command of the seam names no file")
        return
    path = repo / operands[0]
    if not path.is_file():
        unread.append(f"`{operands[0]}`: no such file in the repo")
    elif path.suffix not in READABLE:
        unread.append(f"`{operands[0]}`: ci-downloads reads no `{path.suffix}` file")
    else:
        files.add(path)
