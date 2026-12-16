#!/usr/bin/env python3
"""`job-run --name seam-<n> -- python3 revalidate.py [--cores <k>]
[--run <run-id> --clump <n>]`: revalidation after a fix, in one call (#2866).

In order: `git fetch origin`, `git merge origin/<default>` (`origin/spec-<p>`
on a branch recording one), `selector_check.py command`, and that command
with `TESTS_JOBS=<k>`. With `--run`, the job is declared with `runfile.py job`
before the command starts and closed after it; a refused declaration starts
nothing. `--command` runs a repo's scope or extra run in place of the resolved
command.

It is started under `job-run` by its caller, never by itself: the job-wake mod
and the background-wrap hook read `job-run` off the command line.

The last line is the verdict: `Seam run at: <sha>` (exit 0), `Seam deferred
at: <sha> | <last line>` (exit 75), `seam red (exit <n>)`, or what stopped it
before the run (exit 1, a merge conflict left in the tree).
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))
import shellcmd

RUNFILE = HERE.parent / "implement-spec" / "runfile.py"
DEFERRED = 75


class Stop(Exception):
    pass


def git(*args, ok=(0,)):
    return shellcmd.git(list(args), ok=ok).stdout.strip()


def merge_base_branch():
    """Fetch, then merge the branch's base in. Returns the recorded slice base
    or ''."""
    if git("status", "--porcelain", "--untracked-files=no"):
        raise Stop("tracked files have uncommitted changes: commit first")
    branch = git("branch", "--show-current")
    recorded = git("config", f"branch.{branch}.base", ok=(0, 1))
    git("fetch", "--quiet", "origin")
    ref = f"origin/{recorded}" if recorded else shellcmd.default_branch(".")
    merged = shellcmd.git(["merge", "--no-edit", ref], ok=(0, 1, 128))
    if merged.returncode != 0:
        print(merged.stdout.strip())
        raise Stop(f"git merge {ref} failed: {merged.stderr.strip() or 'see above'}")
    print(f"merged    {ref}: {merged.stdout.strip().splitlines()[0]}", flush=True)
    return recorded


def resolve(slice_base):
    """The command to run, '' when the repo declares no local suite."""
    args = [sys.executable, str(HERE / "selector_check.py"), "command", "--root", "."]
    if slice_base:
        args += ["--slice", "--base", f"origin/{slice_base}"]
    done = subprocess.run(args, capture_output=True, text=True)
    if done.stderr.strip():
        print(done.stderr.strip())
    if done.returncode != 0:
        raise Stop("selector_check.py resolved no command: run nothing on a guess")
    return done.stdout.strip()


def declare(args, *flags):
    done = subprocess.run(
        [
            *[sys.executable, str(RUNFILE), "job", args.run],
            *["--clump", str(args.clump), *flags],
        ],
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        raise Stop(f"runfile.py job refused: {(done.stderr or done.stdout).strip()}")


def run_seam(command):
    """`(status, last output line)`, the output passed through as it comes."""
    last = ""
    with subprocess.Popen(
        ["bash", "-o", "pipefail", "-c", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        env=shellcmd.scrubbed_env(),
    ) as proc:
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            last = line.strip() or last
    return proc.returncode, last


def revalidate(args):
    slice_base = merge_base_branch()
    command = args.command or resolve(slice_base)
    if not command:
        print("no local suite: the PR carries no `Seam run at:` line")
        return 0
    sha = git("rev-parse", "HEAD")
    print(f"seam      {command} at {sha}", flush=True)
    os.environ["TESTS_JOBS"] = str(args.cores)
    if args.run:
        declare(args, "--cores", str(args.cores))
    try:
        status, last = run_seam(command)
    finally:
        if args.run:
            declare(args, "--done")
    if status == 0:
        print(f"Seam run at: {sha}")
    elif status == DEFERRED:
        print(f"Seam deferred at: {sha} | {last}")
    else:
        print(f"seam red (exit {status}) at {sha}")
    return status


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--cores", type=int, default=4, help="TESTS_JOBS, and the declaration"
    )
    ap.add_argument("--run", help="the spec run to declare the job under")
    ap.add_argument("--clump", type=int, help="the clump's lowest ticket, with --run")
    ap.add_argument(
        "--command", help="a scope or extra run, in place of the resolved one"
    )
    args = ap.parse_args(argv)
    if bool(args.run) != (args.clump is not None):
        ap.error("--run and --clump go together")
    if args.cores < 1:
        ap.error("--cores needs a positive count")
    try:
        return revalidate(args)
    except (Stop, shellcmd.CmdError) as exc:
        print(f"revalidate: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
