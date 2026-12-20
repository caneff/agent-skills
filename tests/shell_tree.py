"""A shell file as `shfmt`'s syntax tree, for the gates that read shell commands."""

import json
import subprocess
import sys
from pathlib import Path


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
