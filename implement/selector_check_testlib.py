"""What the seam modules' suites share: the script under test, the seam
section's text, the throwaway repos and the script runners.
"""
# test-only: the selector-check and seam suites'

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import fixture_identity

HERE = Path(__file__).resolve().parent
SCRIPT = str(HERE / "selector_check.py")


def declared(narrowed=True):
    lines = [
        "## End-to-end seam",
        "",
        "- **Seam**: `bash tests/all.sh`",
        "- **Blind to**: the live editor",
    ]
    if narrowed:
        lines.append(
            "- **Narrowed**: `bash tests/all.sh --changed origin/main` over the changed suites"
        )
    return "\n".join(lines) + "\n"


def verdict(r):
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def init_repo(tmp_path):
    """`(root, git)`: an empty repo under an isolated HOME and its git runner."""
    root = tmp_path / "repo"
    root.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
        **fixture_identity.env(),
    }

    def git(*args):
        subprocess.run(
            ["git", *args], cwd=root, env=env, check=True, capture_output=True
        )

    git("init", "-q")
    return root, git


def run_script(*args, home=None):
    env = (
        {**os.environ, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"} if home else None
    )
    return subprocess.run(
        [sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env
    )


SEAM_HEAD = "## End-to-end seam\n\n- **Seam**: `npm test`\n- **Blind to**: x\n"


def two_revs(tmp_path, before, after):
    root, git = init_repo(tmp_path)
    for text in (before, after):
        if text is not None:
            (root / "AGENTS.md").write_text(text)
        git("add", ".")
        git("commit", "-qm", "c", "--allow-empty")
    return root


def seam_section_run(root, a="HEAD~1", b="HEAD"):
    return run_script(
        "seam-section",
        "--root",
        str(root),
        "--base-rev",
        a,
        "--head-rev",
        b,
        home=root.parent,
    )


def assert_differs(root):
    r = seam_section_run(root)
    assert r.returncode == 1 and r.stdout == "differs\n", r.stderr


CI_LINE = "- **CI**: runs the seam on PRs into spec-<p>\n"


def with_ci(line=CI_LINE):
    return declared() + line
