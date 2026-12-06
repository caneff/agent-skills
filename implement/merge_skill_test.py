"""Skill-text pins for #2296: what `implement/SKILL.md` hands a controller and
Chris at a merge, and the one run-close live step three skills point to."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMPLEMENT = (ROOT / "implement" / "SKILL.md").read_text()
DRAIN = (ROOT / "drain" / "SKILL.md").read_text()
SPEC = (ROOT / "implement-spec" / "SKILL.md").read_text()
REF = "implement-spec/references/run-close-live.md"
DEPLOY = "selector_check.py deploy --root . --before <before>"


def test_the_chris_merges_report_block_carries_the_deploy_line_after_the_merge_line():
    block = IMPLEMENT[IMPLEMENT.index("On a brief that carried `--chris-merges`") :]
    block = block[: block.index("- **The controller trailer**")]
    lines = [line.strip() for line in block.splitlines() if line.strip().startswith("! ")]
    assert [line.split()[1] for line in lines] == ["gh", "cd", "cd"]
    assert DEPLOY in lines[1]
    assert "merge-cleanup" in lines[2]


def test_the_ready_for_human_hand_over_carries_deploy_and_the_userscript_reminder():
    text = IMPLEMENT[IMPLEMENT.index("**The one exception: a `ready-for-human`") :]
    text = text[: text.index("## Someone else's repo")]
    assert DEPLOY in text
    for script in ("sudokupad-sync.user.js", "sudokupad-sync.stub.user.js"):
        assert script in text
    assert "reload the puzzle tab" in text


def test_the_merge_runs_deploy_carries_owed_lines_and_names_no_deploy():
    step = IMPLEMENT[IMPLEMENT.index("7. **Deploy** (#2296)") :]
    step = step[: step.index("**The one exception")]
    assert DEPLOY.replace("<before>", "<before>") in step
    assert "Still owed, by eye:" in step and "verbatim" in step
    assert "no deploy declared" in step
    assert "failed deploy" in step


def test_one_run_close_step_is_pointed_to_by_all_three_runners():
    for text in (DRAIN, IMPLEMENT, SPEC):
        assert REF in text
    ref = (ROOT / REF).read_text()
    assert "scenes.html" in ref and "every board box" in ref
    assert re.search(r"not called\s+green before every box", ref)
    # the step is written once: drain no longer carries its own copy
    assert "virtual-monitor run needs no go" not in DRAIN
