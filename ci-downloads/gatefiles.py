"""The local gates ci-downloads reads beside CI's YAML (#2584): justfiles,
shell scripts directly under a `tests/` folder, and hook scripts. Which files
those are, and the shell each one runs. warn-ci-download.sh's path filter
mirrors `is_gate`; its test holds the two together."""

import os
import re
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent / ".." / "all-audits" / "harness")
)
import argvscan
import auditlib

SHELL_SUFFIXES = (".sh", ".bash")

GIT_HOOKS = (".githooks", ".husky")
# git's own hook names: a README or `.gitkeep` beside them is not a script.
HOOK_NAME = re.compile(r"(pre|post|prepare)-[a-z-]+|commit-msg|applypatch-msg|update")


def is_justfile(path):
    return path.name.lower() in ("justfile", ".justfile") or path.suffix == ".just"


def is_gate(path):
    if is_justfile(path):
        return True
    folder = path.parent.name
    if folder in ("tests", "hooks"):
        return path.suffix == ".sh"
    return folder in GIT_HOOKS and (
        path.suffix == ".sh" or bool(HOOK_NAME.fullmatch(path.name))
    )


def is_test_file(path):
    """A file a seam's test runner runs, by name: `*.test.mjs`, `*.spec.mjs`, `*_test.py`,
    `test_*.py`, and the `*.sandbox.mjs` scripts a test shells out to."""
    name = path.name
    if path.suffix == ".py":
        return name.endswith("_test.py") or name.startswith("test_")
    return path.suffix in argvscan.CODE_SUFFIXES and bool(
        re.search(r"\.(test|spec|sandbox)\.[a-z]+$", name)
    )


def walk(root, match=is_gate):
    """The files under `root` that `match` accepts. Test data, installed
    packages, other worktrees and tool-state dot-folders are pruned."""
    keep = auditlib.KEPT_DOT_DIRS | set(GIT_HOOKS)
    skip = auditlib.EXCLUDED_DIRS | {"fixtures"}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [
            d for d in dirs if d not in skip and (d in keep or not d.startswith("."))
        ]
        yield from (
            p for name in files if match(p := Path(folder, name)) and p.is_file()
        )


def ancestors(path):
    """The folders `npx` searches for a package.json: the file's own and each
    one above it, up to the repo root."""
    found = []
    for folder in path.resolve().parents:
        found.append(folder)
        if (folder / ".git").exists():
            break
    return found


def scripts(path, lines):
    """`(first line number, shell script)` for each script in a gate file."""
    if not is_justfile(path):
        yield 1, "\n".join(lines)
        return
    start, block, continued = 0, [], False
    for number, line in enumerate(lines, 1):
        indented = line[:1] in (" ", "\t")
        # A backtick runs in an assignment or a recipe parameter's default.
        backtick = "`" in line and not line.startswith("#")
        if indented or backtick or (block and not line.strip()):
            start = start if block else number
            # `@` and `-` are just's line prefixes, not part of the command.
            block.append(line if continued else re.sub(r"^(\s*)[@-]+", r"\1", line))
        else:
            yield from _recipe(start, block)
            block = []
        continued = line.endswith("\\")
    yield from _recipe(start, block)


def _recipe(start, block):
    """One block of recipe lines as a script, unless it is in another language."""
    if block and _is_shell(block[0].strip()):
        yield start, "\n".join(block)


def _is_shell(first):
    """False for a shebang recipe written in another language."""
    return not first.startswith("#!") or bool(
        auditlib.SHELL_SHEBANG.match(first.encode())
    )
