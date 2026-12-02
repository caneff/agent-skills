"""`extra_runs.py`'s reading of a real seam section: sudokupad-scripts' wording
(#2211), wrapped lines and a fenced example included."""

import sys
from pathlib import Path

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
