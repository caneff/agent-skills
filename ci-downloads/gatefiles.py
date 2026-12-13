"""The local gates ci-downloads reads beside CI's YAML (#2584): justfiles,
shell scripts directly under a `tests/` folder, and hook scripts. Which files
those are, and the shell each one runs. warn-ci-download.sh's path filter
mirrors `is_gate`."""

import os
import re
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent / ".." / "all-audits" / "harness")
)
import auditlib

# The findings a local gate can have: a justfile's `setup` recipe may well
# install a browser or a binary, which a CI step must not do on every run.
CATEGORIES = {"uvx-fetch", "npx-fetch", "pip-install", "curl-pipe-shell"}
GIT_HOOKS = (".githooks", ".husky")


def is_justfile(path):
    return path.name.lower() in ("justfile", ".justfile") or path.suffix == ".just"


def is_gate(path):
    if is_justfile(path):
        return True
    folder = path.parent.name
    if folder in ("tests", "hooks"):
        return path.suffix == ".sh"
    return folder in GIT_HOOKS and path.suffix in ("", ".sh")


def walk(root):
    """The gate files under `root`. Test data, installed packages, other
    worktrees and tool-state dot-folders are pruned."""
    keep = auditlib.KEPT_DOT_DIRS | set(GIT_HOOKS)
    skip = auditlib.EXCLUDED_DIRS | {"fixtures"}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [
            d for d in dirs if d not in skip and (d in keep or not d.startswith("."))
        ]
        yield from (p for name in files if is_gate(p := Path(folder, name)))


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
    for number, line in enumerate([*lines, "end"], 1):
        indented = line[:1] in (" ", "\t")
        backtick = ":=" in line and "`" in line and not line.startswith("#")
        if indented or backtick or (block and not line.strip()):
            start = start if block else number
            # `@` and `-` are just's line prefixes, not part of the command.
            block.append(line if continued else re.sub(r"^(\s*)[@-]+", r"\1", line))
        elif block:
            if _is_shell(block[0].strip()):
                yield start, "\n".join(block)
            block = []
        continued = line.endswith("\\")


def _is_shell(first):
    """False for a shebang recipe written in another language."""
    return not first.startswith("#!") or bool(
        auditlib.SHELL_SHEBANG.match(first.encode())
    )
