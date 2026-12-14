"""What the backstop's modules share: its one failure, the night's records, the
git and tracker calls and the per-repo file names."""

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
import shellcmd
import tracker as issue_tracker

GREEN, RED, INCONCLUSIVE = 0, 1, 2
Ctx = collections.namedtuple("Ctx", "root repo default log_dir tracker")

# `sha` is the commit the full run read, `detail` the failing suites on red,
# else the reason, `ref` where the log is, `run` a CI run's id.
Night = collections.namedtuple(
    "Night", "outcome sha detail ref run", defaults=(None, None, None, None)
)


class BackstopError(Exception):
    """A step failed; the message is the reason put in the night's note."""


def repo_slug(ctx):
    """`owner__name`: the repo as one file-name component."""
    return ctx.repo.replace("/", "__")


def git(args, cwd=None):
    """Stdout of `git <args>`, stripped; `BackstopError` on any failure."""
    try:
        return shellcmd.git(args, cwd=cwd).stdout.strip()
    except shellcmd.CmdError as exc:
        raise BackstopError(str(exc)) from exc


def asked(call, *args):
    """`call(*args)`, a call on the tracker; its `TrackerError` is this script's one failure."""
    try:
        return call(*args)
    except issue_tracker.TrackerError as exc:
        raise BackstopError(str(exc)) from exc


def seam_log(ctx):
    return ctx.log_dir / f"full-seam-{repo_slug(ctx)}.log"


def last_green_path(ctx):
    return ctx.log_dir / f"last-green-{repo_slug(ctx)}"


def reported_runs_path(ctx):
    return ctx.log_dir / f"reported-runs-{repo_slug(ctx)}"


def verdicts_path(ctx):
    return ctx.log_dir / f"selector-verdicts-{repo_slug(ctx)}.jsonl"
