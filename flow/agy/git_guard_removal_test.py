"""agy's `git-guard` wiring refuses a forced removal that would lose work (#2491).

Beside hooks_test.py, which is over the file-size cap and cannot grow.
"""

import json
import subprocess
from pathlib import Path

from hooks_test import (
    AGY_DIR,
    _guard_handler,
    _isolated_env,
    _run_handler,
)


def test_the_git_guard_refuses_a_forced_removal_of_a_dirty_worktree(
    tmp_path: Path,
) -> None:
    """Through the command `hooks.json` wires, so an unwired guard fails it."""
    repo, worktree = tmp_path / "repo", tmp_path / "wt"
    env = _isolated_env(tmp_path)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t.invalid"]
    subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True)
    for args in (
        ["commit", "-q", "--allow-empty", "-m", "init"],
        ["worktree", "add", "-q", "--detach", str(worktree)],
    ):
        subprocess.run([*git, *args], env=env, check=True)
    (worktree / "untracked").write_text("work\n", encoding="utf-8")

    res = _run_handler(
        _guard_handler("git-guard")["command"],
        AGY_DIR,
        tmp_path,
        f"git -C {repo} worktree remove --force {worktree}",
    )
    out = json.loads(res.stdout)
    assert out["decision"] == "deny", out
    assert f"! git worktree remove --force {worktree}" in out["reason"], out
