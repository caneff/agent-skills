"""Closing check of spec #2295, end to end at the repo's seam.

Drives the spec's acceptance through its public boundaries: the deploy
command exactly as `implement/SKILL.md` hands it to a controller and to Chris,
run against a repo that declares a `Deploy` line and one that does not; the
one run-close live step the three runners point to; and the performance CLI
reading a suite run made under crap-audit's Node hook.

Blind to: anything a human reads rather than a test asserts: whether a model
follows a skill's prose, whether a present `SKILL.md` instruction is also
unambiguous, and the harness behaviours around them (#925). Whether a real
merge deploys the live rig is the closing check's one open of the real thing,
not this file's.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMPLEMENT = (ROOT / "implement" / "SKILL.md").read_text()
SEAM = "## End-to-end seam\n\n- **Seam**: `true`\n- **Blind to**: x\n"
DEPLOY = (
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


def test_every_merge_route_deploys_with_before_filled_and_carries_owed_lines(
    tmp_path,
):
    (tmp_path / "AGENTS.md").write_text(SEAM + DEPLOY)
    for line in skill_deploy_lines():
        done = run_skill_line(line, tmp_path, "abc1234")
        assert done.returncode == 0, (line, done.stderr)
        out = done.stdout.splitlines()
        assert "since abc1234" in out, line
        assert "deploy: Still owed, by eye: the scroller overlay" in out, line
        assert "deploy: noise" not in out, line


def test_a_repo_with_no_deploy_line_deploys_nothing_and_says_so(tmp_path):
    (tmp_path / "AGENTS.md").write_text(SEAM)
    for line in skill_deploy_lines():
        done = run_skill_line(line, tmp_path, "abc1234")
        assert (done.returncode, done.stdout.strip()) == (0, "no deploy declared")


def test_the_hand_over_carries_the_deploy_line_after_merge_and_the_reload_reminder():
    text = IMPLEMENT[IMPLEMENT.index("**The one exception: a `ready-for-human`") :]
    text = text[: text.index("## Someone else's repo")]
    assert re.search(r"^! .*selector_check\.py deploy ", text, re.M)
    assert "reload the puzzle tab" in text
    for script in ("sudokupad-sync.user.js", "sudokupad-sync.stub.user.js"):
        assert f"`{script}`" in text


def test_one_run_close_live_step_is_shared_and_looks_at_every_board_box():
    ref = "implement-spec/references/run-close-live.md"
    for skill in ("drain", "implement", "implement-spec"):
        assert ref in (ROOT / skill / "SKILL.md").read_text(), skill
    step = (ROOT / ref).read_text()
    assert "scenes.html" in step
    assert re.search(r"not called\s+green before every box", step)


def record_and_read(tmp_path, node_options):
    out, repo = tmp_path / "rec", tmp_path / "repo"
    repo.mkdir()
    junit = '<testsuite><testcase classname="a" name="t" time="9.0"/></testsuite>'
    env = {**os.environ, "NODE_OPTIONS": node_options}
    perf = str(ROOT / "performance" / "audit.py")
    suite = f"printf '%s' '{junit}' > {out}/junit.xml"
    recorded = subprocess.run(
        [sys.executable, perf, "--record", str(out), "--", "sh", "-c", suite],
        env=env,
        capture_output=True,
        text=True,
    )
    assert recorded.returncode == 0, recorded.stderr
    stamp = json.loads((out / "run.json").read_text())
    read = subprocess.run(
        [sys.executable, perf, "--run", str(repo), "--repo-name", "r"]
        + ["--recording", str(out)],
        capture_output=True,
        text=True,
    )
    return stamp, read


def test_the_performance_lens_refuses_a_suite_run_under_crap_audits_hook(tmp_path):
    hook = f"--require {ROOT}/crap-audit/node-coverage-hook.cjs"
    stamp, read = record_and_read(tmp_path, hook)
    assert stamp["instrumented"] is True
    assert read.returncode == 2
    assert "ran instrumented" in read.stderr


def test_the_performance_lens_reads_an_uninstrumented_run(tmp_path):
    stamp, read = record_and_read(tmp_path, "--max-old-space-size=4096")
    assert stamp["instrumented"] is False
    assert "instrumented" not in read.stderr
