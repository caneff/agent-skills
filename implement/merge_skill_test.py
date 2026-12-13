"""#2296: every `selector_check.py deploy` line `implement/references/` hands a
controller or Chris at a merge runs the repo's `Deploy` line as written.

The hand-over's reload reminder and the shared run-close live step are prose
only (#1414): no test here pins their wording."""

import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from selector_check_test import SEAM_HEAD, deploy_repo

# The controller's merge step and the worker's PR hand-over live in two files.
IMPLEMENT = "".join(
    (HERE / "references" / name).read_text() for name in ("merge.md", "pr.md")
)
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
        [sys.executable, str(HERE / "selector_check.py"), *argv],
        capture_output=True,
        text=True,
    )


def test_every_deploy_line_the_skill_hands_out_fills_before_and_carries_owed_lines(
    tmp_path,
):
    root, sha = deploy_repo(tmp_path, SEAM_HEAD + DEPLOY_LINE)
    for line in skill_deploy_lines():
        done = run_skill_line(line, root, sha)
        assert done.returncode == 0, (line, done.stdout + done.stderr)
        out = done.stdout.splitlines()
        assert f"since {sha}" in out, line
        assert "deploy: Still owed, by eye: the scroller overlay" in out, line
        assert "deploy: noise" not in out, line


def test_every_deploy_line_the_skill_hands_out_says_none_is_declared(tmp_path):
    root, sha = deploy_repo(tmp_path, SEAM_HEAD)
    for line in skill_deploy_lines():
        done = run_skill_line(line, root, sha)
        assert (done.returncode, done.stdout.strip()) == (0, "no deploy declared")
