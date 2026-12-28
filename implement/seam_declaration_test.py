import sys
from pathlib import Path

import pytest
import seam_declaration
from selector_check_testlib import SEAM_HEAD, run_script

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "implement-spec"))
import frontier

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


def test_an_agents_file_that_is_not_utf8_is_a_reason_not_a_crash(tmp_path):
    (tmp_path / "AGENTS.md").write_bytes(b"## End-to-end seam\n\xff\xfe\n")
    text, why = seam_declaration.agents_text(str(tmp_path))
    assert text is None and "no AGENTS.md could be read" in why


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


def test_an_indented_quotation_is_not_a_declaration():
    text = (
        "## End-to-end seam\n\n- a doc quotes another repo's block:\n\n"
        "    ```\n"
        "    - **Seam**: `npm run test:e2e`\n"
        "    - **Blind to**: the live editor\n"
        "    ```\n"
    )
    assert not seam_declaration.declaration(text), seam_declaration.declaration(text)


@pytest.mark.parametrize(
    "line",
    [
        "- **Seam**: bash tests/all.sh",
        "- **Seam:** bash tests/all.sh",
        "- **Seam**:**x**",
        "- Seam: plain",
        "* __Blind to__: a thing",
        "- **Seam**:**",
    ],
)
def test_the_declaration_parses_a_key_line_as_frontier_does(line):
    pair = frontier.key_line(line)
    got = seam_declaration.declaration("## End-to-end seam\n" + line + "\n")
    assert got == ({pair[0]: pair[1]} if pair else {}), (line, got, pair)


def test_a_continuation_indented_four_spaces_is_still_the_value():
    text = (
        "## End-to-end seam\n\n- **Seam**: `just test`\n"
        "- **Blind to**: the live app\n"
        "    and how a link renders\n"
    )
    assert (
        seam_declaration.declaration(text)["blind to"]
        == "the live app and how a link renders"
    ), seam_declaration.declaration(text)


def test_an_indented_paragraph_after_a_blank_line_is_still_the_value():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n\n"
        "  and a later paragraph\n"
    )
    assert (
        seam_declaration.declaration(text)["blind to"]
        == "the live app and a later paragraph"
    ), seam_declaration.declaration(text)


def test_a_blank_line_ends_a_key_line_that_is_no_list_item():
    text = (
        "## End-to-end seam\n\n**Blind to**: the live app\n\n"
        "    $ bash tests/all.sh   # an example run\n"
    )
    assert seam_declaration.declaration(text)["blind to"] == "the live app", (
        seam_declaration.declaration(text)
    )


def test_a_blank_line_then_a_line_at_the_item_depth_ends_the_item():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n\n"
        "The gate runs the suites.\n"
    )
    assert seam_declaration.declaration(text)["blind to"] == "the live app", (
        seam_declaration.declaration(text)
    )


def test_a_declaration_nested_under_a_parent_bullet_still_reads():
    text = (
        "## End-to-end seam\n\n- Declaration:\n"
        "  - **Seam**: `just test`\n  - **Blind to**: the live app\n"
    )
    got = seam_declaration.declaration(text)
    assert got["seam"] == "`just test`", got
    assert got["blind to"] == "the live app", got


@pytest.mark.parametrize(
    "after",
    [
        "- Run the gate before merging",
        "> quoted aside",
        "<!-- keep in sync with CI -->",
        "The gate runs the suites.",
    ],
)
def test_a_line_that_does_not_wrap_the_item_is_not_joined(after):
    text = "## End-to-end seam\n\n- **Blind to**: the live app\n" + after + "\n"
    assert seam_declaration.declaration(text)["blind to"] == "the live app", after


def test_a_fence_after_the_value_is_not_part_of_it():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n"
        "  ```\n  echo hi\n  ```\n  and more\n"
    )
    assert seam_declaration.declaration(text)["blind to"] == "the live app", (
        seam_declaration.declaration(text)
    )


def test_a_wrapped_value_stops_at_the_next_heading():
    text = (
        "## End-to-end seam\n\n- **Blind to**: the live app\n"
        "## Next\n- **Seam**: elsewhere\n"
    )
    assert seam_declaration.declaration(text) == {"blind to": "the live app"}, (
        seam_declaration.declaration(text)
    )
