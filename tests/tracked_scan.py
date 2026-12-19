"""What the scanners in `tests/` share: the tracked-file listing, where a word appears in it,
and which Python is test code.

A Python file is test code by its path (`*_test.py`, `conftest.py`, under `tests/` or a
`fixtures/` directory) or by opting in with a line of its own, `# test-only: <whose helper>`.
A helper module split out of a test file takes the line; `unmarked_helper_test.py` fails one
that only suites import and that lacks it."""

import io
import os
import re
import subprocess
import tokenize
from pathlib import Path

# A leaked GIT_DIR would point these at the caller's index; a home of ours keeps
# a global excludes file from deciding what `add -A` tracks.
GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "HOME": "/nonexistent",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def seed_repo(root, files):
    """Make `root` a git repo that tracks `files`, a `{path: text}` map, and return it
    as a string."""
    subprocess.run(["git", "init", "-q"], cwd=root, env=GIT_ENV, check=True)
    for rel, text in files.items():
        p = Path(root, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    subprocess.run(["git", "add", "-A"], cwd=root, env=GIT_ENV, check=True)
    return str(root)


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
    """Whether the module at `path` under `root` carries the `# test-only:` line,
    as a comment of its own and not as text in a string. An unreadable file
    raises."""
    source = Path(root, path).read_bytes()
    if not MARKER.search(source):
        return False
    return any(
        token.start[1] == 0 and MARKER.match(token.string.encode())
        for token in tokenize.tokenize(io.BytesIO(source).readline)
    )


def module_names(path):
    """Every name an import may give the file at `path`: `a/b.py` is `b` and `a.b`."""
    parts = path.removesuffix(".py").removesuffix("/__init__").split("/")
    return [".".join(parts[i:]) for i in range(len(parts))]


def is_suite_code(root, path):
    """Whether `path` is a suite, a `conftest.py` or an opted-in helper,
    whichever directory it sits in."""
    name = path.rsplit("/", 1)[-1]
    return name.endswith("_test.py") or name == "conftest.py" or opted_in(root, path)


def in_fixtures(path):
    """Whether `path` sits under a `fixtures/` directory."""
    return "fixtures" in path.split("/")[:-1]


def is_test_code(root, path):
    """Whether the tracked Python file `path` under `root` is test code."""
    return path.startswith("tests/") or in_fixtures(path) or is_suite_code(root, path)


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
