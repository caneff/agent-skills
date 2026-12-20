# all.sh: repo-wide
"""A class check (#2959): no seam key documented as not gate text is in
`implement/seam_gate.py` `gate_text`, and every key any module reads from the
seam section is documented one way or the other. Repo-wide, since a new reader
may land in any directory."""

import ast
import re
import subprocess
from pathlib import Path

import pytest
import seam_gate

ROOT = Path(__file__).resolve().parent.parent


def _classified(label):
    """The lowercased keys of closing-ticket.md's `<label>:` paragraph."""
    doc = (ROOT / "implement-spec/references/closing-ticket.md").read_text()
    found = re.findall(rf"^{label}: (.*?)(?=^\S[^\n]*text:|\n\n)", doc, re.M | re.S)
    assert len(found) == 1, f"closing-ticket.md needs one `{label}:` paragraph"
    keys = {" ".join(x.split()).lower() for x in re.findall(r"`([^`]+)`", found[0])}
    assert keys, f"the `{label}:` paragraph names no key"
    return sorted(keys)


def _readers():
    """`{path: tree}` of each tracked module that reads the seam section: the
    reader itself and whatever imports `declaration` from it."""
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.py"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    trees = {}
    for path in filter(None, listed.split("\0")):
        if path.endswith(("_test.py", "testlib.py")):
            continue
        source = (ROOT / path).read_text()
        if "closing_ticket" not in source and "declaration" not in source:
            continue  # no reader, and some tracked fixtures do not parse
        tree = ast.parse(source)
        if path == "implement-spec/closing_ticket.py" or any(
            isinstance(node, ast.ImportFrom)
            and node.module == "closing_ticket"
            and "declaration" in [a.name for a in node.names]
            for node in ast.walk(tree)
        ):
            trees[path] = tree
    return trees


def _literals(tree):
    """`{name: strings}` for names a `for` over literal rows, or a choice of
    literals (`a if x else b`), binds."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
            rows = ast.literal_eval(node.iter)
            for target, column in zip(
                node.target.elts, zip(*rows, strict=True), strict=True
            ):
                names[target.id] = column
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.IfExp):
            choices = [node.value.body, node.value.orelse]
            if all(isinstance(c, ast.Constant) for c in choices):
                names[node.targets[0].id] = [c.value for c in choices]
    return names


def _is_declaration(node):
    """Whether `node` is the dict a seam section declared: `found`, or the
    reading call itself (with any `or {}`)."""
    return bool(re.match(r"\(?(found$|declaration\()", ast.unparse(node)))


def _keys_of(tree):
    """Every key `tree` looks up in a declaration. A lookup this cannot read,
    or a declaration held under another name, fails, never skips."""
    names = _literals(tree)
    keys, held = set(), set()
    for node in ast.walk(tree):
        looked_up = []
        if isinstance(node, ast.Assign):
            target = ast.unparse(node.targets[0]).strip("()")
            if target.split(",")[0] == "found":
                held.update(map(id, ast.walk(node.value)))
        elif isinstance(node, ast.Attribute) and node.attr == "get":
            held.update(map(id, ast.walk(node.value)))
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and _is_declaration(node.value)
        ):
            looked_up = [node.slice]
        elif (
            isinstance(node, ast.Compare)
            and isinstance(node.ops[0], ast.In | ast.NotIn)
            and _is_declaration(node.comparators[0])
        ):
            looked_up = [node.left]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and _is_declaration(node.func.value)
        ):
            looked_up = node.args[:1]
        for key in looked_up:
            if isinstance(key, ast.Constant):
                keys.add(key.value)
            else:
                keys.update(names[key.id])  # KeyError: an unreadable lookup
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node.func) in (
            "declaration",
            "section_keys",
        ):
            assert id(node) in held, f"not held as `found`: {ast.unparse(node)}"
    return keys


def test_every_seam_key_any_module_reads_is_classified():
    readers = _readers()
    keys = {path: _keys_of(tree) for path, tree in readers.items()}
    assert "advisory checks" in keys["implement/seam_declaration.py"]
    assert "deploy" in keys["implement/seam_deploy.py"]
    assert "listing" in keys["implement/seam_listing.py"]
    gate, not_gate = set(_classified("Gate text")), set(_classified("Not gate text"))
    assert not gate & not_gate
    assert set().union(*keys.values()) - gate - not_gate == set()


def _gate_text_of(key, prose):
    """The gate text of a section declaring only `key`."""
    return seam_gate.gate_text(f"## End-to-end seam\n\n- **{key}**: `marker` {prose}\n")


@pytest.mark.parametrize("key", _classified("Not gate text"))
def test_a_key_documented_as_not_gate_text_is_not_in_the_gate_text(key):
    assert "marker" not in _gate_text_of(key, "(the PR fuzz runs it)")


@pytest.mark.parametrize("key", _classified("Gate text"))
def test_a_key_documented_as_gate_text_is_in_the_gate_text(key):
    # No run word: one would keep the line whatever `gate_text` does with the key.
    assert "marker" in _gate_text_of(key, "(over the bundle)")
