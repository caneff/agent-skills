"""A shell file as `shfmt`'s syntax tree, for the gates that read shell commands."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pinned_gate

SHEBANG_E = re.compile(r"#!.*\s-[a-zA-Z]*e")


def parse(prefix, shfmt, path):
    """(tree, text) of `path`. A file `shfmt` cannot parse exits, named: it was
    not checked."""
    data = Path(path).read_bytes()
    r = subprocess.run(
        [shfmt, "-ln", "bash", "--to-json"], input=data, capture_output=True
    )
    if r.returncode != 0:
        sys.exit(
            f"{prefix}: shfmt cannot parse {path}, so it was not checked: "
            f"{r.stderr.decode(errors='replace').strip()}"
        )
    return json.loads(r.stdout), data.decode(errors="replace")


def nodes(node):
    """Every dict in shfmt's JSON tree."""
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from nodes(child)
    elif isinstance(node, list):
        for child in node:
            yield from nodes(child)


def words(call):
    """A command's words that are plain literals, others as ""."""
    return [
        parts[0].get("Value", "") if len(parts) == 1 else ""
        for parts in (arg.get("Parts", []) for arg in call.get("Args", []))
    ]


def sets_errexit(tree, text):
    if SHEBANG_E.match(text.partition("\n")[0]):
        return True
    for node in nodes(tree):
        if node.get("Type") != "CallExpr":
            continue
        argv = words(node)
        if argv[:1] != ["set"]:
            continue
        for i, arg in enumerate(argv[1:], 1):
            if not arg.startswith("-") or arg.startswith("--"):
                continue
            if "e" in arg or (arg.endswith("o") and argv[i + 1 : i + 2] == ["errexit"]):
                return True
    return False


def parse_source(prefix, project, folder, source):
    """(tree, text) of the shell `source`, written under `folder`."""
    path = Path(folder, "a.sh")
    path.write_text(source)
    return parse(prefix, pinned_gate.pinned(prefix, "shfmt", str(project)), path)
