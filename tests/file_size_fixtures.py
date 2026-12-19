"""Shared names of the file-size gate's suites: throwaway repos whose
`origin/main` is the base a change is judged against, and `check-file-size.py`
run on them as a command. A helper module, so no suite imports another."""
# test-only: the file-size gate suites' shared fixtures

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "../common"))
import fixture_identity
from tracked_scan import GIT_ENV

CHECK = Path(__file__).resolve().parent / "check-file-size.py"
LIST = "tests/file-size-exceptions.txt"
CAP = 20480


def git(root, *args):
    subprocess.run(
        ["git", *fixture_identity.c_args(), *args],
        cwd=root,
        env=GIT_ENV,
        check=True,
        capture_output=True,
    )


def write(root, path, size, head=""):
    full = root / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text((head + "x\n" * size)[:size])


def make_repo(tmp_path):
    """A repo holding `big.py` over the cap and listed, committed as
    `origin/main`, with `origin/HEAD` naming it."""
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "big.py", CAP + 100)
    write(tmp_path, "small.py", 100)
    (tmp_path / LIST).parent.mkdir()
    (tmp_path / LIST).write_text("# why\nbig.py\n")
    (tmp_path / "docs/agents").mkdir(parents=True)
    (tmp_path / "docs/agents/review-generated-paths.txt").write_text("vendored/\n")
    (tmp_path / ".skill-lock.json").write_text('{"skills": {"lockedskill": {}}}')
    (tmp_path / ".extra-skills.json").write_text('{"extraskill": {}}')
    commit(tmp_path)
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(
        tmp_path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"
    )
    return tmp_path


def commit(root):
    git(root, "add", "-A")
    git(root, "commit", "-qm", "c")


def check(root, *args):
    run = subprocess.run(
        [sys.executable, str(CHECK), *args],
        cwd=root,
        env=GIT_ENV,
        capture_output=True,
        text=True,
    )
    return run.returncode, run.stdout + run.stderr


PAD = "# pad\n" * (CAP // 6 + 10)
OLD = "def moved():\n    return 1\n\n\ndef _hidden():\n    return 2\n\n\ndef kept():\n    return 3\n"


def based(root, caller="from big import moved\n", extra=None):
    """Commit a base holding the over-cap `big.py` and its callers, and make
    it `origin/main`."""
    (root / "big.py").write_text(OLD + PAD)
    (root / "caller.py").write_text(caller)
    for name, text in (extra or {}).items():
        (root / name).write_text(text)
    (root / LIST).write_text("big.py\n")
    commit(root)
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")


def split(root, piece="def moved():\n    return 1\n", piece_name="piece.py"):
    (root / "big.py").write_text(
        "def _hidden():\n    return 2\n\n\ndef kept():\n    return 3\n"
    )
    (root / piece_name).write_text(piece)
    (root / LIST).write_text("# none\n")
    commit(root)
