#!/usr/bin/env python3
"""`job-run --name seam-<n> -- python3 revalidate.py [--cores <k>]
[--run <run-id> --clump <n>]`: revalidation after a fix, in one call (#2866).

In order: `git fetch origin`, `git merge origin/<default>` (`origin/spec-<p>`
on a branch recording one), `selector_check.py command`, and that command
with `TESTS_JOBS=<k>`. `--command`
runs a repo's scope in place of the resolved command; `--extra` runs an extra
run on HEAD as it is, with no fetch or merge. With `--run`, the job is declared with `runfile.py job`
before the command starts and closed after it; a refused declaration starts
nothing.

It is started under `job-run` by its caller, never by itself: the job-wake mod
and the background-wrap hook read `job-run` off the command line.

A green run of the resolved command on a PR into the default branch leaves its
`selector:` comment for `pr_tail.py` to post (`seam_listing.py`).

The last line is the verdict: `Seam run at: <sha>` (exit 0), `Seam deferred
at: <sha> | <last line>` (exit 75), `seam red (exit <n>)`, or what stopped it
before the run (exit 1, a merge conflict left in the tree).
"""

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "common"))
sys.path.insert(0, str(HERE.parent / "implement-spec"))
import shellcmd
from clump_repo import recorded_base
from holds import LoopError
from seam_listing import comment_body, listing_file, record_listing

RUNFILE = HERE.parent / "implement-spec" / "runfile.py"
DEFERRED = 75


class Stop(Exception):
    pass


def git(*args, ok=(0,)):
    return shellcmd.git(list(args), ok=ok).stdout.strip()


def require_committed():
    if git("status", "--porcelain", "--untracked-files=no"):
        raise Stop("tracked files have uncommitted changes: commit first")


def merge_in_base():
    """Fetch, then merge the branch's base in. Returns the recorded slice base
    or ''."""
    require_committed()
    base = recorded_base(".", git("branch", "--show-current"))
    git("fetch", "--quiet", "origin")
    default = shellcmd.default_branch(".")
    ref = f"origin/{base}"
    merged = shellcmd.git(["merge", "--no-edit", ref], ok=(0, 1, 128))
    if merged.returncode != 0:
        print(merged.stdout.strip())
        raise Stop(f"git merge {ref} failed: {merged.stderr.strip() or 'see above'}")
    print(f"merged    {ref}: {merged.stdout.strip().splitlines()[0]}", flush=True)
    return "" if ref == default else base


def resolve(slice_base):
    """The command to run, '' when the repo declares no local suite."""
    args = [sys.executable, str(HERE / "selector_check.py"), "command", "--root", "."]
    if slice_base:
        args += ["--slice", "--base", f"origin/{slice_base}"]
    done = shellcmd.run(args, ok=None)
    if done.stderr.strip():
        print(done.stderr.strip())
    if done.returncode != 0:
        raise Stop("selector_check.py resolved no command: run nothing on a guess")
    return done.stdout.strip()


def declare(args, *flags):
    done = shellcmd.run(
        [
            *[sys.executable, str(RUNFILE), "job", args.run],
            *["--clump", str(args.clump), *flags],
        ],
        ok=None,
    )
    if done.returncode != 0:
        raise Stop(f"runfile.py job refused: {(done.stderr or done.stdout).strip()}")


def run_seam(command):
    """`(status, last output line)`."""
    status, out = shellcmd.stream(["bash", "-o", "pipefail", "-c", command])
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    return status, lines[-1] if lines else ""


def revalidate(args):
    if args.extra:
        # An extra run covers the checkout the seam run covered: no merge.
        require_committed()
        command, owes_listing = args.extra, False
    else:
        slice_base = merge_in_base()
        command = args.command or resolve(slice_base)
        # A scope is not the narrowed command, and the backstop reads no slice PR.
        owes_listing = not args.command and not slice_base
    if not command:
        print("no local suite: the PR carries no `Seam run at:` line")
        return 0
    sha = git("rev-parse", "HEAD")
    state = listing_file("state.json")
    listed = owes_listing and record_listing(".", state)
    print(f"seam      {command} at {sha}", flush=True)
    os.environ["TESTS_JOBS"] = str(args.cores)
    if args.run:
        declare(args, "--cores", str(args.cores))
    try:
        status, last = run_seam(command)
    finally:
        if args.run:
            # Said, never raised: it must not replace the run's verdict.
            try:
                declare(args, "--done")
            except (Stop, shellcmd.CmdError) as exc:
                print(f"revalidate: job record still open, close it by hand: {exc}")
    if status == 0:
        if listed:
            listing_file(sha).write_text(comment_body(".", state), encoding="utf-8")
        said = f"Extra run green at: {sha}" if args.extra else f"Seam run at: {sha}"
    elif status == DEFERRED:
        said = f"{'Extra run' if args.extra else 'Seam'} deferred at: {sha} | {last}"
    else:
        said = f"{'extra run' if args.extra else 'seam'} red (exit {status}) at {sha}"
    print(said)
    return status


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--cores", type=int, default=4, help="TESTS_JOBS, and the declaration"
    )
    ap.add_argument("--run", help="the spec run to declare the job under")
    ap.add_argument("--clump", type=int, help="the clump's lowest ticket, with --run")
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--command", help="a scope, in place of the resolved command")
    what.add_argument("--extra", help="an extra run, on HEAD as it is: no merge")
    args = ap.parse_args(argv)
    if bool(args.run) != (args.clump is not None):
        ap.error("--run and --clump go together")
    if args.cores < 1:
        ap.error("--cores needs a positive count")
    try:
        return revalidate(args)
    except (Stop, LoopError, shellcmd.CmdError) as exc:
        print(f"revalidate: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
