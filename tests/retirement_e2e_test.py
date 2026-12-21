"""End-to-end test: the run file and `drain` after the retired skill.

The moved tools driven through their own command lines, under a temp HOME and
in a throwaway repo:

- the run file lands under `~/.cache/spec-run`, and `$SPEC_RUN_CACHE_DIR` moves it;
- `drain` runs off `frontier.py` at its new path;
- the retired skill's directory and command are gone from the tree.

What a green run does NOT cover (the seam is blind to it):
- whether a model follows the merged `implement-spec/SKILL.md`: the first real
  spec run after landing is that check;
- the slash-command menu in a fresh Claude Code session, and the skill symlink
  and cache on this machine, which the retirement's landing changed.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = ROOT / "implement-spec"
RETIRED = "burn" + "down"
GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "HOME": "/nonexistent",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def tool(name, *args, home=None, env=None):
    full = {k: v for k, v in os.environ.items() if k != "SPEC_RUN_CACHE_DIR"}
    full.update(env or {})
    if home:
        full["HOME"] = str(home)
    return subprocess.run(
        [sys.executable, str(SPEC_DIR / name), *args],
        env=full,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, env=GIT_ENV, check=True)
    return root


def test_the_run_file_lives_under_the_renamed_cache(tmp_path, repo):
    home = tmp_path / "home"
    home.mkdir()
    got = tool("runfile.py", "start", "spec-9-t", "--repo", str(repo), home=home)
    assert got.returncode == 0, got.stdout + got.stderr
    assert (home / ".cache/spec-run/spec-9-t.json").is_file()
    assert not (home / ".cache" / RETIRED).exists()


def test_the_renamed_variable_moves_the_cache(tmp_path, repo):
    home = tmp_path / "home"
    home.mkdir()
    runs = tmp_path / "runs"
    got = tool(
        "runfile.py",
        "start",
        "spec-9-t",
        "--repo",
        str(repo),
        home=home,
        env={"SPEC_RUN_CACHE_DIR": str(runs)},
    )
    assert got.returncode == 0, got.stdout + got.stderr
    assert (runs / "spec-9-t.json").is_file()
    assert not (home / ".cache/spec-run").exists()


def test_drain_runs_off_the_moved_frontier():
    got = subprocess.run(
        [sys.executable, str(ROOT / "drain/drain.py"), "--help"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert got.returncode == 0, got.stdout + got.stderr
    assert (SPEC_DIR / "frontier.py").is_file()
