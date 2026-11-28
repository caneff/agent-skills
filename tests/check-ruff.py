#!/usr/bin/env python3
"""The lint and format gate (#2067, #2070): `ruff check` and `ruff format
--check` under the repo's `ruff.toml`, over the Python files git tracks, minus the audits' excluded directories
(`auditlib.tracked_source`) and whatever `ruff.toml` excludes.

    check-ruff.py [--changed <base>]

Run from the repo root (`tests/ruff.test.sh` does). ruff is the one the
lockfile pins, run with `uv run --locked`, never `uvx`. `CHECK_RUFF_PROJECT`
names the uv project to run it from (default: the checkout holding this
file); the gate's tests point a scratch repo at this checkout with it.

`--changed <base>` lints the Python files the diff `<base>...HEAD` touches. A
change to what decides the verdict for every file (the ruff config, the
pinned version, this checker, the excluded set) lints the whole repo
instead. A diff with no Python file in it passes, and says so.

Exit 0 when ruff ran both and found nothing, 1 otherwise: a violation, a ruff or
uv that could not run, a diff git could not produce. A check that did not
run is never a pass (defect class 1)."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "all-audits" / "harness"))
import auditlib

# A change to any of these changes the verdict for every file, not only its own.
WIDENING = (
    "ruff.toml",
    "pyproject.toml",
    "uv.lock",
    "tests/check-ruff.py",
    "all-audits/harness/auditlib.py",
)


def changed_paths(base):
    r = subprocess.run(
        ["git", "diff", "--name-only", "-z", "--no-renames", f"{base}...HEAD"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        sys.exit(f"check-ruff: cannot diff {base}...HEAD: {r.stderr.strip()}")
    return [p for p in r.stdout.split("\0") if p]


def pinned_ruff(project):
    """The ruff binary the project's lockfile installs. Asked of the project's
    own interpreter, because `uv run ruff` falls back to any ruff on PATH when
    the project has none, and that one is unpinned."""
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
                "from ruff.__main__ import find_ruff_bin; print(find_ruff_bin())",
            ],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        sys.exit("check-ruff: uv is not on PATH, so ruff did not run")
    if r.returncode != 0:
        sys.exit(
            f"check-ruff: ruff did not run: {project}'s locked environment has no ruff:\n"
            f"{(r.stdout + r.stderr).strip()}"
        )
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--changed", metavar="BASE")
    args = ap.parse_args()

    files = [p for p in auditlib.tracked_source(".") if p.endswith(".py")]
    if args.changed:
        changed = changed_paths(args.changed)
        widened = sorted(set(changed) & set(WIDENING))
        if widened:
            print(f"check-ruff: {', '.join(widened)} changed: linting the whole repo")
        else:
            touched = set(changed)
            files = [p for p in files if p in touched]
            if not files:
                print(
                    f"check-ruff: no tracked Python file changed since {args.changed}: nothing to lint"
                )
                return 0
    if not files:
        sys.exit("check-ruff: git tracks no Python file here, so ruff checked nothing")

    ruff = pinned_ruff(os.environ.get("CHECK_RUFF_PROJECT") or str(HERE.parent))
    verdict = 0
    for label, argv in (
        ("check", ["check", "--output-format", "concise"]),
        ("format", ["format", "--check"]),
    ):
        r = subprocess.run(
            [
                ruff,
                *argv,
                "--config",
                "ruff.toml",
                "--force-exclude",
                "--no-cache",
                "--",
                *files,
            ],
            capture_output=True,
            text=True,
        )
        out = (r.stdout + r.stderr).rstrip()
        if r.returncode == 0:
            print(f"check-ruff: {label}: {len(files)} files: {out}")
        elif r.returncode == 1:
            print(out)
            verdict = 1
        else:
            sys.exit(
                f"check-ruff: ruff {label} did not run (exit {r.returncode}):\n{out}"
            )
    return verdict


if __name__ == "__main__":
    sys.exit(main())
