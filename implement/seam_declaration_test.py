"""`implement/seam_declaration.py`: the `Visual` lines and the `--base` ref."""

import pytest
import seam_declaration
import seam_gate
from selector_check_testlib import SEAM_HEAD, run_script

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
