"""No tracked code carries a permission-skipping flag (#2714).

# all.sh: repo-wide (scans every tracked file)

`flow/RULES.md` § Work bans the flag; `flow/claude/hooks/block-footguns.py`
refuses it in a Bash command, and this holds it out of files. Exempt: `docs/`,
tests (`*_test.py`, `*.test.*`) and the guard itself, which names what it
refuses.
"""

from pathlib import Path

import pytest
from tracked_scan import hits, seed_repo

ROOT = str(Path(__file__).resolve().parent.parent)
LITERALS = (b"--dangerously-skip-permissions", b"bypasspermissions")
GUARD = "flow/claude/hooks/block-footguns.py"


def is_exempt(path):
    name = path.rsplit("/", 1)[-1]
    return (
        path == GUARD
        or path.startswith("docs/")
        or name.endswith("_test.py")
        or ".test." in name
    )


def offenders(root):
    """`path:line` for each tracked, non-exempt line under `root` holding a literal."""
    return [
        f"{path}:{number}"
        for literal in LITERALS
        for path, number, _ in hits(root, literal)
        if not is_exempt(path)
    ]


def test_no_tracked_code_skips_permissions():
    bad = offenders(ROOT)
    assert bad == [], f"a permission-skipping flag is in tracked code: {bad}"


@pytest.fixture
def repo(tmp_path):
    return lambda files: seed_repo(tmp_path, files)


def test_the_flag_in_code_is_found(repo):
    root = repo(
        {
            "a/driver.py": 'F = ["--dangerously-skip-permissions"]\n',
            "b/settings.json": '{"defaultMode": "bypassPermissions"}\n',
            "c.py": 'F = ["--permission-mode", "auto"]\n',
        }
    )
    assert offenders(root) == ["a/driver.py:1", "b/settings.json:1"]


def test_exempt_paths_pass(repo):
    line = "--dangerously-skip-permissions bypassPermissions\n"
    files = dict.fromkeys(
        ("docs/research/r.md", "a/x_test.py", "a/x.test.sh", GUARD), line
    )
    assert offenders(repo(files)) == []
