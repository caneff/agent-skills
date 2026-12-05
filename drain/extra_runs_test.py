"""`extra_runs.py`'s reading of a real seam section: sudokupad-scripts' wording
(#2211), wrapped lines and a fenced example included."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).absolute().parent))
sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / "implement"))
import extra_runs

SECTION = """## End-to-end seam

- **Seam**: `npm test`
- Extra run: every change also runs `npm run test:live:changed`, the live files its diff touches (a path it
  cannot place widens it).
- Extra run: a change to a `// ==UserScript==` header line other than `@version`, or a new script, also runs `npm run
  test:tampermonkey`.

```
`rm -rf /`
```
"""


def test_a_real_section_names_extra_runs_and_a_wrapped_command_is_read_whole():
    assert extra_runs.named(SECTION)
    assert not extra_runs.named("## End-to-end seam\n\n- **Seam**: `npm test`\n")
    answer = "extra run: `npm run test:tampermonkey`\nextra run: `npm run test:live:changed`\nextra runs: 2\n"
    assert extra_runs.triggered(answer, SECTION) == (
        ["npm run test:tampermonkey", "npm run test:live:changed"],
        None,
    )


def test_a_command_only_a_fenced_example_holds_is_refused():
    commands, why = extra_runs.triggered(
        "extra run: `rm -rf /`\nextra runs: 1", SECTION
    )
    assert commands is None and "not a command the seam section names" in why


def test_text_after_the_closing_count_is_no_answer():
    commands, why = extra_runs.triggered("extra runs: 0\nbut wait", SECTION)
    assert commands is None and "no closing" in why


def test_a_why_paragraph_after_the_closing_count_is_read_past():
    # The judge's answer on sudokupad-scripts PR 1550 (#2268).
    answer = (
        "extra run: `npm run test:live:changed`\nextra runs: 1\n\n"
        "why: every change runs `npm run test:live:changed`. The only header lines that changed are "
        "`@version` lines, and no script file is new, so `npm run test:tampermonkey` is not triggered.\n"
    )
    assert extra_runs.triggered(answer, SECTION) == (
        ["npm run test:live:changed"],
        None,
    )
    assert extra_runs.triggered("extra runs: 0\nwhy: docs only", SECTION) == ([], None)


@pytest.mark.parametrize(
    "tail",
    [
        "why: docs only\n\nbut wait",
        "why: docs only\nextra run: `npm run test:tampermonkey`",
        "why: docs only\nextra runs: many",
    ],
)
def test_a_why_paragraph_hides_no_other_trailing_text(tail):
    commands, why = extra_runs.triggered(f"extra runs: 0\n\n{tail}", SECTION)
    assert commands is None and "no closing" in why


def test_only_a_block_that_says_extra_run_offers_a_command_to_run():
    section = SECTION + "\n- The full suite `npm run test:live` is no gate.\n"
    commands, why = extra_runs.triggered(
        "extra run: `npm test`\nextra runs: 1", section
    )
    assert commands is None and "not a command" in why
    commands, why = extra_runs.triggered(
        "extra run: `npm run test:live`\nextra runs: 1", section
    )
    assert commands is None and "not a command" in why


def test_the_commands_a_report_names_count_only_when_an_extra_run_block_holds_them():
    sha = "a" * 40
    body = (
        f"Extra run at: {sha} | npm run test:tampermonkey | 19 pass, 0 fail\n"
        f"Extra run at: {sha} | npm run test:fuzz:smoke | 90 pass, 0 fail\n"
    )
    assert extra_runs.reported(body, SECTION) == ["npm run test:tampermonkey"]
