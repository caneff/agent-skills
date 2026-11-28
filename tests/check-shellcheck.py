#!/usr/bin/env python3
"""The shell gate (#2068): `shellcheck -S error` over the shell files git
tracks, minus the audits' excluded directories (`auditlib.tracked_source`).
A shell file is a tracked `*.sh` or any tracked file whose first line is a
`sh`, `bash`, `dash` or `ksh` shebang. Warnings and style notes stay out of
the gate; they are audit material (#2011).

    check-shellcheck.py [--changed <base>]

Run from the repo root (`tests/shellcheck.test.sh` does). shellcheck is the
binary the lockfile pins (shellcheck-py), run from the project's own
environment with `uv run --locked`, never one found on PATH.
`CHECK_SHELLCHECK_PROJECT` names the uv project to take it from (default: the
checkout holding this file); the gate's tests point a scratch repo at this
checkout with it.

`--changed <base>` checks the shell files the diff `<base>...HEAD` touches. A
change to what decides the verdict for every file (the lockfile, the pinned
version, this checker, the excluded set) checks the whole repo instead. A diff
with no shell file in it passes, and says so.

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
import auditlib

# A change to any of these changes the verdict for every file, not only its own.
WIDENING = (
    "pyproject.toml",
    "uv.lock",
    ".shellcheckrc",
    "tests/check-shellcheck.py",
    "all-audits/harness/auditlib.py",
)
SHEBANG = re.compile(rb"#!\s*(?:/\S*/env\s+(?:-S\s+)?|/\S*/)(?:ba|da|k)?sh(?:\s|$)")


def is_shell(path):
    if path.endswith(".sh"):
        return True
    try:
        with open(path, "rb") as f:
            first = f.readline(200)
    except OSError:
        return False
    return bool(SHEBANG.match(first))


def changed_paths(base):
    r = subprocess.run(
        ["git", "diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        sys.exit(f"check-shellcheck: cannot diff {base}...HEAD: {r.stderr.strip()}")
    return [p for p in r.stdout.split("\0") if p]


def pinned_shellcheck(project):
    """The shellcheck binary the project's lockfile installs: in the scripts
    directory of the project's own locked environment, never on PATH."""
    try:
        r = subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                "--project",
                project,
                "python",
                "-c",
                "import sysconfig; print(sysconfig.get_path('scripts'))",
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        sys.exit("check-shellcheck: uv is not on PATH, so shellcheck did not run")
    if r.returncode != 0:
        sys.exit(
            f"check-shellcheck: shellcheck did not run: {project}'s locked environment failed:\n"
            f"{(r.stdout + r.stderr).strip()}"
        )
    binary = Path(r.stdout.strip()) / "shellcheck"
    if not binary.is_file():
        sys.exit(
            f"check-shellcheck: shellcheck did not run: {project}'s locked environment has no shellcheck"
        )
    return str(binary)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--changed", metavar="BASE")
    args = ap.parse_args()

    files = [p for p in auditlib.tracked_source(".") if is_shell(p)]
    if args.changed:
        changed = changed_paths(args.changed)
        widened = sorted(set(changed) & set(WIDENING))
        if widened:
            print(
                f"check-shellcheck: {', '.join(widened)} changed: checking the whole repo"
            )
        else:
            touched = set(changed)
            files = [p for p in files if p in touched]
            if not files:
                print(
                    f"check-shellcheck: no tracked shell file changed since {args.changed}: nothing to check"
                )
                return 0
    if not files:
        sys.exit(
            "check-shellcheck: git tracks no shell file here, so shellcheck checked nothing"
        )

    binary = pinned_shellcheck(
        os.environ.get("CHECK_SHELLCHECK_PROJECT") or str(HERE.parent)
    )
    r = subprocess.run(
        [binary, "-S", "error", "-f", "gcc", "--", *files],
        capture_output=True,
        text=True,
    )
    out = (r.stdout + r.stderr).rstrip()
    if r.returncode == 0:
        print(f"check-shellcheck: {len(files)} files: clean at error severity")
        return 0
    if r.returncode == 1:
        print(out)
        return 1
    sys.exit(f"check-shellcheck: shellcheck did not run (exit {r.returncode}):\n{out}")


if __name__ == "__main__":
    sys.exit(main())
