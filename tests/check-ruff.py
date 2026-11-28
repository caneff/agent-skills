#!/usr/bin/env python3
"""The lint and format gate (#2067, #2070): `ruff check` and `ruff format
--check` under the repo's `ruff.toml`, over the Python files git tracks,
minus the audits' excluded directories (`auditlib.tracked_source`) and
whatever `ruff.toml` excludes.

    check-ruff.py [--changed <base>]

Run from the repo root (`tests/ruff.test.sh` does). ruff is the one the
lockfile pins, run from the project's own locked environment
(`pinned_gate.pinned`), never `uvx` or one on PATH. `CHECK_RUFF_PROJECT`
names the uv project to run it from (default: the checkout holding this
file); the gate's tests point a scratch repo at this checkout with it.

`--changed <base>` lints the Python files the diff `<base>...HEAD` touches. A
change to what decides the verdict for every file (the ruff config, the
pinned version, this checker, the excluded set) lints the whole repo
instead. A diff with no Python file in it passes, and says so.

ruff resolves the file set once (`ruff check --show-files`, which applies
`ruff.toml`'s excludes), and both passes run on exactly that set, so each
success line counts the files ruff read.

Exit 0 when ruff ran both and found nothing, 1 otherwise: a violation, a
ruff or uv that could not run, a diff git could not produce. A check that did
not run is never a pass (defect class 1)."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "all-audits" / "harness"))
sys.path.insert(0, str(HERE))
import auditlib
import pinned_gate

PREFIX = "check-ruff"
# A change to any of these changes the verdict for every file, not only its own.
WIDENING = (
    "ruff.toml",
    "pyproject.toml",
    "uv.lock",
    "tests/check-ruff.py",
    "tests/pinned_gate.py",
    "all-audits/harness/auditlib.py",
)


def resolved(ruff, files):
    """The files ruff reads of `files`, after `ruff.toml`'s excludes."""
    r = subprocess.run(
        [
            ruff,
            "check",
            "--show-files",
            "--force-exclude",
            "--config",
            "ruff.toml",
            "--",
            *files,
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        sys.exit(
            f"{PREFIX}: ruff could not resolve the files (exit {r.returncode}):\n"
            f"{(r.stdout + r.stderr).strip()}"
        )
    return [os.path.relpath(line) for line in r.stdout.splitlines() if line]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--changed", metavar="BASE")
    args = ap.parse_args()

    files = pinned_gate.scope(
        PREFIX,
        auditlib.tracked_source("."),
        args.changed,
        WIDENING,
        "Python",
        lambda p: p.endswith(".py"),
    )
    if not files:
        return 0
    project = os.environ.get("CHECK_RUFF_PROJECT") or str(HERE.parent)
    ruff = pinned_gate.pinned(PREFIX, "ruff", project)
    files = resolved(ruff, files)
    if not files:
        if args.changed:
            print(f"{PREFIX}: ruff.toml excludes every changed file: nothing to lint")
            return 0
        sys.exit(f"{PREFIX}: ruff.toml excludes every tracked Python file")
    verdict = 0
    for label, argv in (
        ("check", ["check", "--output-format", "concise"]),
        ("format", ["format", "--check"]),
    ):
        r = subprocess.run(
            [ruff, *argv, "--config", "ruff.toml", "--no-cache", "--", *files],
            capture_output=True,
            text=True,
        )
        out = (r.stdout + r.stderr).rstrip()
        if r.returncode == 0:
            print(f"{PREFIX}: {label}: {len(files)} files read: {out}")
        elif r.returncode == 1:
            print(out)
            verdict = 1
        else:
            sys.exit(
                f"{PREFIX}: ruff {label} did not run (exit {r.returncode}):\n{out}"
            )
    return verdict


if __name__ == "__main__":
    sys.exit(main())
