"""What the scanners in `tests/` share: the tracked-file listing, where a word appears in it,
and which Python is test code.

A Python file is test code by its path (`*_test.py`, `conftest.py`, under `tests/` or a
`fixtures/` directory) or by opting in with a line of its own, `# test-only: <whose helper>`.
A helper module split out of a test file takes the line."""

import os
import re
import subprocess
from pathlib import Path

# A leaked GIT_DIR would point these at the caller's index; a home of ours keeps
# a global excludes file from deciding what `add -A` tracks.
GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "HOME": "/nonexistent",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def tracked(root, *pathspecs):
    """The tracked paths under `root`, as bytes. A listing git cannot give, or an empty one,
    raises: nothing scanned is not nothing found."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", *pathspecs],
        cwd=root,
        check=True,
        env=GIT_ENV,
        capture_output=True,
    ).stdout.split(b"\0")
    paths = [raw for raw in listed if raw]
    if not paths:
        raise RuntimeError(f"git ls-files lists nothing under {root}")
    return paths


MARKER = re.compile(rb"^# test-only: \S", re.MULTILINE)


def opted_in(root, path):
    """Whether the module at `path` under `root` carries the `# test-only:` line.
    An unreadable file raises."""
    return bool(MARKER.search(Path(root, path).read_bytes()))


def is_test_code(root, path):
    """Whether the tracked Python file `path` under `root` is test code."""
    *dirs, name = path.split("/")
    return (
        name.endswith("_test.py")
        or name == "conftest.py"
        or dirs[:1] == ["tests"]
        or "fixtures" in dirs
        or opted_in(root, path)
    )


def production_python(root):
    """The tracked `*.py` paths under `root` that are not test code."""
    paths = [os.fsdecode(raw) for raw in tracked(root, "*.py")]
    return [p for p in paths if not is_test_code(root, p)]


def hits(root, word):
    """(path, line number, line) for each tracked line under `root` that holds `word` (lower-case
    bytes) in any case. A path that holds it counts as line 0."""
    found = []
    for raw in tracked(root):
        path = os.fsdecode(raw)
        if word in raw.lower():
            found.append((path, 0, raw))
        full = Path(root, path)
        if full.is_file() and not full.is_symlink():
            for number, line in enumerate(full.read_bytes().split(b"\n"), 1):
                if word in line.lower():
                    found.append((path, number, line))
    return found
