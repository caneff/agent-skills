"""`implement/seam_declaration.py`, moved out of `selector_check_test.py` with the module."""

import pytest
import seam_declaration
import seam_gate
from selector_check_test import SEAM_HEAD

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
