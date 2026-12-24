"""The gate a repo declares in its `## End-to-end seam` section (AGENTS.md):
the scripts its `Seam`, `Narrowed` and `Slice` commands run, and the test
files by name. `gatefiles.is_gate` knows only the folders a gate usually sits
in; a repo whose gate is `node run-tests.mjs` has none of them (#3225)."""

import json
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
INTERPRETERS = {"node", "python", "python3", "bash", "sh", "zsh", "tsx", "deno"}
# Flags that run code or a module, with no script file named.
INLINE = {"-c", "-e", "-p", "-m", "--eval", "--print"}
# Interpreter flags whose value is the next word, not the script.
VALUED = {"-r", "--require", "--import", "--loader", "--experimental-loader"}
PACKAGE_RUNNERS = {"npm", "pnpm", "yarn", "bun"}
# What a package runner does that is no `package.json` script.
BUILTINS = {
    "ci", "clean-install", "install", "i", "add", "remove", "rm", "update", "up",
    "exec", "x", "dlx", "init", "link", "pack", "publish", "audit", "outdated",
    "prune", "rebuild", "cache", "config", "install-test", "it", "dedupe",
}  # fmt: skip
# Commands that name no script file of the repo's own.
TOOLS = {
    "pytest", "cargo", "go", "jest", "vitest", "mocha", "tsc", "eslint", "ruff",
    "mypy", "cd", "echo", "true", "false", "exit", "export", "set", "test", "[",
    "printf", "git",
}  # fmt: skip
READABLE = argvscan.CODE_SUFFIXES | set(gatefiles.SHELL_SUFFIXES)


def read(repo):
    """The `Seam` of `repo`, never a guess: a section that cannot be read or
    names no command is `declared` with an `unread` line."""
    repo = Path(repo)
    try:
        text, why = seam_declaration.agents_text(repo)
    except ValueError as e:  # not UTF-8: agents_text catches only OSError
        text, why = None, f"not read ({' '.join(str(e).split())[:80]})"
    if text is None:
        # No AGENTS.md is nothing declared; one that exists but cannot be
        # read is not "nothing".
        if (repo / "AGENTS.md").exists():
            return Seam(True, [], [f"AGENTS.md: {why}"])
        return Seam(False, [], [])
    keys = seam_declaration.declaration(text)
    if keys is None:
        return Seam(False, [], [])
    files, unread = set(), []
    commands = [
        seam_declaration.command_of(keys[k])
        for k in ("seam", "narrowed", "slice")
        if k in keys
    ]
    commands = [c for c in commands if c]
    if not commands:
        unread.append(
            "AGENTS.md § End-to-end seam: no `Seam`, `Narrowed` or `Slice` command"
        )
    for command in commands:
        _command(repo, command, (), files, unread)
    files |= set(gatefiles.walk(repo, gatefiles.is_test_file))
    return Seam(True, sorted(files), list(dict.fromkeys(unread)))


def _command(repo, text, seen, files, unread):
    for pipeline in shellscan.pipelines(text):
        for words, _ in pipeline:
            _words(repo, [str(w) for w in words], seen, files, unread)


def _words(repo, words, seen, files, unread):
    _, words = shellscan.leading(words)
    if not words:
        return
    name = Path(words[0]).name
    if name == "uv" and words[1:2] == ["run"]:
        rest = words[2:]
        shellscan.skip_flags(rest, shellscan.VALUE_FLAGS)
        _words(repo, rest, seen, files, unread)
        return
    rest = list(words[1:])
    inline = False
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        inline = inline or flag in INLINE
        if flag in VALUED and rest:
            del rest[0]
    operands = rest  # from the first non-flag word on
    if name == "bun" and operands[:1] and Path(operands[0]).suffix in READABLE:
        _file(repo, operands[:1], "", files, unread)
    elif name in PACKAGE_RUNNERS:
        _package_runner(repo, name, operands, seen, files, unread)
    elif name in INTERPRETERS:
        if not inline:  # inline code or a module names no file
            _file(repo, operands[:1], f"`{name}` names no script", files, unread)
    elif "/" in words[0] or Path(words[0]).suffix in READABLE:
        _file(repo, [words[0]], "", files, unread)
    elif name not in TOOLS:
        unread.append(f"`{name}`: a command of the seam that names no script file")


def _package_runner(repo, runner, operands, seen, files, unread):
    """`npm run x`, `npm test`, `yarn x`: follow the script into package.json."""
    operands = [w for w in operands if not w.startswith("-")]
    head = operands[0] if operands else ""
    if head in ("run", "run-script"):
        script = operands[1] if len(operands) > 1 else ""
    elif head in ("test", "t"):
        script = "test"
    elif head in BUILTINS or runner in ("npm", "bun") or not head:
        return  # npm ci, npm install: no script to read
    else:
        script = head  # `yarn lint`, `pnpm lint`
    _package_script(repo, runner, script, seen, files, unread)


def _package_script(repo, runner, script, seen, files, unread):
    label = f"`{runner} {script}`"
    if script in seen:
        return
    manifest = repo / "package.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        scripts = data.get("scripts") if isinstance(data, dict) else None
        if not isinstance(scripts, dict):
            raise ValueError("no `scripts` object")
    except (OSError, ValueError) as e:
        unread.append(
            f"{label}: package.json not read ({' '.join(str(e).split())[:80]})"
        )
        return
    if script not in scripts:
        unread.append(f"{label}: no such script in package.json")
    for n in (f"pre{script}", script, f"post{script}"):
        if isinstance(scripts.get(n), str):
            _command(repo, scripts[n], (*seen, script), files, unread)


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
