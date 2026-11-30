#!/usr/bin/env python3
"""The shell gate (#2068): `shellcheck -S error` over the shell files git
tracks, minus the audits' excluded directories (`auditlib.tracked_source`).
A shell file is a tracked `*.sh` or any tracked file whose first line is a
`sh`, `bash`, `dash` or `ksh` shebang. Warnings and style notes stay out of
the gate; they are audit material (#2011).

    check-shellcheck.py [--changed <base>]

Run from the repo root (`tests/shellcheck.test.sh` does). shellcheck is the
binary the lockfile pins (shellcheck-py), taken from the project's own locked
environment (`pinned_gate.pinned`), never one found on PATH. It runs with
`--norc` and without `SHELLCHECK_OPTS`, so no rc file and no variable of the
caller's can disable a check: the verdict depends on the repo alone.
`CHECK_SHELLCHECK_PROJECT` names the uv project to take it from (default: the
checkout holding this file); the gate's tests point a scratch repo at this
checkout with it.

`--changed <base>` checks the shell files the diff `<base>...HEAD` touches. A
change to what decides the verdict for every file (the lockfile, the pinned
version, this checker, the excluded set) checks the whole repo instead. A diff
with no shell file in it passes, and says so. A tracked file the checker
cannot open to read its shebang fails the gate, named.

Exit 0 when shellcheck ran and found nothing, 1 otherwise: a finding, a
shellcheck or uv that could not run, a diff git could not produce. A check that
did not run is never a pass (defect class 1)."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "all-audits" / "harness"))
sys.path.insert(0, str(HERE))
import auditlib
import pinned_gate

PREFIX = "check-shellcheck"
# A change to any of these changes the verdict for every file, not only its own.
WIDENING = (
    "pyproject.toml",
    "uv.lock",
    "tests/check-shellcheck.py",
    "tests/pinned_gate.py",
    "all-audits/harness/auditlib.py",
)
SHEBANG = re.compile(rb"#!\s*(?:/\S*/env\s+(?:-S\s+)?|/\S*/)(?:ba|da|k)?sh(?:\s|$)")


def is_shell(path):
    if path.endswith(".sh"):
        return True
    try:
        with Path(path).open("rb") as f:
            first = f.readline(200)
    except OSError as e:
        sys.exit(f"{PREFIX}: cannot read {path} to tell whether it is shell: {e}")
    return bool(SHEBANG.match(first))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--changed", metavar="BASE")
    args = ap.parse_args()

    files = pinned_gate.scope(
        PREFIX,
        auditlib.tracked_source("."),
        args.changed,
        WIDENING,
        "shell",
        is_shell,
    )
    if not files:
        return 0
    project = os.environ.get("CHECK_SHELLCHECK_PROJECT") or str(HERE.parent)
    binary = pinned_gate.pinned(PREFIX, "shellcheck", project)
    env = {k: v for k, v in os.environ.items() if k != "SHELLCHECK_OPTS"}
    r = subprocess.run(
        [binary, "--norc", "-S", "error", "-f", "gcc", "--", *files],
        capture_output=True,
        text=True,
        env=env,
    )
    out = (r.stdout + r.stderr).rstrip()
    if r.returncode == 0:
        print(f"{PREFIX}: {len(files)} files: clean at error severity")
        return 0
    if r.returncode == 1:
        print(out)
        return 1
    sys.exit(f"{PREFIX}: shellcheck did not run (exit {r.returncode}):\n{out}")


if __name__ == "__main__":
    sys.exit(main())
