"""The scaffolding the pinned-tool gate tests share (`check_ruff_test.py`,
`check_shellcheck_test.py`): a scratch repo holding a gate's files, the seam
run in it, a uv project that pins nothing, and a PATH without uv.

The scratch repo has no uv project of its own: the gate's project variable
points its `uv run --locked` at this checkout, whose lockfile pins the tool, so
no test downloads one."""

# test-only: the pinned-tool gate suites'

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "common"))
import fixture_identity

# What every gate's scratch repo needs beside its own checker and suite.
SHARED_FILES = (
    "tests/all.sh",
    "flow/settings-env-names.sh",
    "flow/claude/settings.json",
    "tests/pinned_gate.py",
    "all-audits/harness/auditlib.py",
    "common/shellcmd.py",
)
# What tests/all.sh and a gate need on PATH, uv left out.
TOOLS_BUT_UV = (
    "bash",
    "git",
    "python3",
    "dirname",
    "mktemp",
    "rm",
    "cat",
    "awk",
    "cut",
    "grep",
    "sort",
    "head",
    "tr",
    "wc",
    "nproc",
    "date",
    "mv",
    "touch",
    "sleep",
    "env",
)


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def commit(repo, message):
    git(repo, "add", "-A")
    git(repo, *fixture_identity.c_args(), "commit", "-qm", message)


def rev(repo):
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def make_repo(tmp_path, gate_files, files):
    """A committed scratch repo holding the shared files, `gate_files` copied
    from this checkout and `files` ({path: text}) written fresh."""
    repo = tmp_path / "repo"
    for rel in SHARED_FILES + tuple(gate_files):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, repo / rel)
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    git(repo, "init", "-q")
    commit(repo, "base")
    return repo


def seam(repo, project_var, *args, env=None):
    """`bash tests/all.sh <args>` in the repo, the gate's project variable
    pointed at this checkout; returns (exit code, stdout + stderr)."""
    run_env = {
        **os.environ,
        "TESTS_RUN_DIR": "off",
        "TESTS_JOBS": "1",
        project_var: str(ROOT),
    }
    run_env.pop("TESTS_CHANGED_BASE", None)
    run_env.update(env or {})
    r = subprocess.run(
        ["bash", "tests/all.sh", *args],
        cwd=repo,
        env=run_env,
        capture_output=True,
        text=True,
    )
    return r.returncode, r.stdout + r.stderr


def suite(repo, script, project_var):
    """A gate's suite script run directly, without `tests/all.sh` around it:
    (exit code, stdout + stderr)."""
    r = subprocess.run(
        ["bash", script],
        cwd=repo,
        env={**os.environ, project_var: str(ROOT)},
        capture_output=True,
        text=True,
    )
    return r.returncode, r.stdout + r.stderr


def bare_project(tmp_path, name):
    """A locked uv project that pins no tool at all."""
    bare = tmp_path / name
    bare.mkdir()
    (bare / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "0"\nrequires-python = ">=3.12"\n'
        '[tool.uv]\npackage = false\npython-preference = "only-system"\n'
    )
    subprocess.run(
        ["uv", "lock", "--offline", "--project", str(bare)],
        check=True,
        capture_output=True,
    )
    return bare


def path_without_uv(tmp_path):
    """A PATH holding every tool the seam needs except uv."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in TOOLS_BUT_UV:
        (bin_dir / tool).symlink_to(shutil.which(tool))
    return str(bin_dir)
