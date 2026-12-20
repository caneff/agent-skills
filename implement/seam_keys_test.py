"""A class check (#2959): no seam key documented as not gate text is in
`implement/seam_gate.py` `gate_text`, and every key any module reads from the
seam section is documented one way or the other. Repo-wide, since a new reader
may land in any directory.

(Also: `implement/seam_declaration.py`: the `Visual` lines and the `--base` ref.)
"""

import ast
import re
import subprocess
from pathlib import Path

import pytest
import seam_declaration
import seam_gate
from selector_check_testlib import SEAM_HEAD, run_script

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


# --- `visual_in` (#2087): the optional visual-check lines drain reads ---
VISUAL = (
    "- **Visual**: `node shots.mjs --out {out}`\n"
    "- **Visual paths**: `solve.html`, `css/*.css` (what a user sees)\n"
)


def test_a_visual_line_is_read_with_its_command_and_its_paths():
    visual, why = seam_declaration.visual_in(SEAM_HEAD + VISUAL)
    assert why is None
    assert visual.command == "node shots.mjs --out {out}"
    assert visual.paths == ("solve.html", "css/*.css")


def test_no_visual_line_is_no_visual_check_and_no_reason():
    assert seam_declaration.visual_in(SEAM_HEAD) == (None, None)


def test_a_visual_line_in_a_fence_is_an_example_not_a_declaration():
    text = SEAM_HEAD + "\n```\n" + VISUAL + "```\n"
    assert seam_declaration.visual_in(text) == (None, None)


@pytest.mark.parametrize(
    "text, why",
    [
        ("# Notes\n\nno section\n", "no `## End-to-end seam` section"),
        (SEAM_HEAD + "- **Visual**: **\n", "`Visual` line names no command"),
        (
            SEAM_HEAD + "- **Visual paths**: `a.css`\n",
            "`Visual paths` line with no `Visual` line",
        ),
        (
            SEAM_HEAD + "- **Visual**: `node shots.mjs --out {out}`\n",
            "no `Visual paths` line",
        ),
        (
            SEAM_HEAD + "- **Visual**: `node shots.mjs`\n- **Visual paths**: `a.css`\n",
            "does not name `{out}`",
        ),
        (
            SEAM_HEAD
            + "- **Visual**: `node shots.mjs --out {out}`\n- **Visual paths**: none\n",
            "`Visual paths` line names no path",
        ),
    ],
)
def test_a_visual_declaration_that_cannot_be_read_names_why_and_is_never_no_check(
    text, why
):
    visual, found = seam_declaration.visual_in(text)
    assert visual is None and why in found


def test_an_unreadable_agents_file_is_a_visual_reason(tmp_path):
    visual, why = seam_declaration.visual_of(str(tmp_path))
    assert visual is None and "no AGENTS.md could be read" in why


def test_visual_lines_are_not_gate_text():
    plain = seam_gate.gate_text(seam_gate.seam_section(SEAM_HEAD))
    declared = SEAM_HEAD + VISUAL.replace(
        "(what a user sees)", "(it runs on every page)"
    )
    assert seam_gate.gate_text(seam_gate.seam_section(declared)) == plain


@pytest.mark.parametrize(
    "changed, touches",
    [
        (["solve.html", "README"], True),
        (["README", "css/sub/b.css"], True),
        (["README", "docs/x.md"], False),
        ([], False),
    ],
)
def test_visual_paths_say_whether_a_changed_file_matches_a_declared_glob(
    changed, touches
):
    visual, _ = seam_declaration.visual_in(SEAM_HEAD + VISUAL)
    assert seam_declaration.visual_touches(visual, changed) is touches


def test_command_base_rewrites_every_changed_ref_and_never_a_following_flag(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(
        "## End-to-end seam\n\n- **Narrowed**: `a --changed origin/main && b --changed=origin/main`\n"
    )
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert r.stdout == "a --changed origin/spec-7 && b --changed=origin/spec-7\n"
    (root / "AGENTS.md").write_text(
        "## End-to-end seam\n\n- **Narrowed**: `a --changed --coverage`\n"
    )
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert r.stdout == "a --changed --coverage\n" and "had no effect" in r.stderr


def test_command_base_says_so_when_the_command_takes_its_ref_another_way(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "AGENTS.md").write_text(
        "## End-to-end seam\n\n- **Narrowed**: `node changed-tests.mjs origin/main`\n"
    )
    r = run_script("command", "--root", str(root), "--base", "origin/spec-7")
    assert r.returncode == 0 and r.stdout == "node changed-tests.mjs origin/main\n"
    assert "--base origin/spec-7 had no effect" in r.stderr


def test_the_advisory_checks_line_is_not_gate_text():
    plain = seam_gate.gate_text(seam_gate.seam_section(SEAM_HEAD))
    declared = SEAM_HEAD + "- **Advisory checks**: `fuzz` (the PR fuzz runs it)\n"
    assert seam_gate.gate_text(seam_gate.seam_section(declared)) == plain
