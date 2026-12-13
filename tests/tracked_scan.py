"""Where a word appears in a repo's tracked files, for the suites that keep a retired name out."""

import os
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
