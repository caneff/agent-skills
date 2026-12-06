"""Skill-text pins for #2296: what `implement/SKILL.md` hands a controller and
Chris at a merge, and the one run-close live step three skills point to."""

import re
import shlex
import subprocess
import sys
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
    lines = [
        line.strip() for line in block.splitlines() if line.strip().startswith("! ")
    ]
    assert [line.split()[1] for line in lines] == ["gh", "cd", "cd"]
    assert DEPLOY in lines[1]
    assert "merge-cleanup" in lines[2]


def test_the_ready_for_human_hand_over_line_runs_and_names_the_userscript_reminder(
    tmp_path,
):
    text = IMPLEMENT[IMPLEMENT.index("**The one exception: a `ready-for-human`") :]
    text = text[: text.index("## Someone else's repo")]
    line = re.search(r"^! (.*selector_check\.py deploy .*)$", text, re.M).group(1)
    argv = shlex.split(line.split("selector_check.py", 1)[1].replace("<before>", "abc"))
    (tmp_path / "AGENTS.md").write_text("## End-to-end seam\n\n- **Seam**: `true`\n")
    argv[argv.index("--root") + 1] = str(tmp_path)
    done = subprocess.run(
        [sys.executable, str(ROOT / "implement" / "selector_check.py"), *argv],
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout.strip()) == (0, "no deploy declared")
    reminder = re.findall(r"`(sudokupad-sync[\w.]*\.user\.js)`", text)
    assert reminder == ["sudokupad-sync.user.js", "sudokupad-sync.stub.user.js"]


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


# --- every deploy line the skill hands out runs the repo's Deploy line ---


DEPLOY_SEAM = "## End-to-end seam\n\n- **Seam**: `true`\n- **Blind to**: x\n"
DEPLOY_LINE = (
    "- **Deploy**: `sh -c 'echo since {before}; "
    "echo Still owed, by eye: the scroller overlay; echo noise'`\n"
    "- **Owed marker**: `Still owed, by eye:`\n"
)


def skill_deploy_lines():
    """Every `selector_check.py deploy` command line the skill text hands out:
    the controller's merge step and Chris's hand-over."""
    found = re.findall(r"^(?:! )?(.*selector_check\.py deploy .*)$", IMPLEMENT, re.M)
    assert len(found) >= 2, found
    return found


def run_skill_line(line, root, before):
    command = line.split("selector_check.py", 1)[1].replace("<before>", before)
    argv = shlex.split(command)
    argv[argv.index("--root") + 1] = str(root)
    return subprocess.run(
        [sys.executable, str(ROOT / "implement" / "selector_check.py"), *argv],
        capture_output=True,
        text=True,
    )


def test_every_deploy_line_the_skill_hands_out_fills_before_and_carries_owed_lines(
    tmp_path,
):
    (tmp_path / "AGENTS.md").write_text(DEPLOY_SEAM + DEPLOY_LINE)
    for line in skill_deploy_lines():
        done = run_skill_line(line, tmp_path, "abc1234")
        assert done.returncode == 0, (line, done.stderr)
        out = done.stdout.splitlines()
        assert "since abc1234" in out, line
        assert "deploy: Still owed, by eye: the scroller overlay" in out, line
        assert "deploy: noise" not in out, line


def test_every_deploy_line_the_skill_hands_out_says_none_is_declared(tmp_path):
    (tmp_path / "AGENTS.md").write_text(DEPLOY_SEAM)
    for line in skill_deploy_lines():
        done = run_skill_line(line, tmp_path, "abc1234")
        assert (done.returncode, done.stdout.strip()) == (0, "no deploy declared")
