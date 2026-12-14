"""What drain's hand-over comment says was tried (#2631): one line per try, with what the
worker committed in it and how it ended. The contract: `drain/CONTRACT.md`.
"""

import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_errors
import drain_shell
from scratch_run import one_line

SUBJECTS_SHOWN = 5


def head(ctx, branch):
    """The branch's sha, or current main's when the branch is not there yet: what a try's
    commits are counted from. `None` when neither can be read."""
    for rev in (branch, ctx.default):
        try:
            return drain_shell.git(["rev-parse", "--verify", "-q", rev], cwd=ctx.root)
        except (drain_errors.DrainError, OSError):
            continue
    return None


def commits(ctx, branch, since):
    """What `branch` gained since `since`; a failed read is said, never "no new commit"."""
    try:
        if since is None:
            raise drain_errors.DrainError("no start sha")
        out = drain_shell.git(
            # not main's commits, which a worker's merge or rebase brings along
            [
                "log",
                "--reverse",
                "--format=%h %s",
                f"{since}..{branch}",
                f"^{ctx.default}",
                "--",
            ],
            cwd=ctx.root,
        )
    except (drain_errors.DrainError, OSError) as exc:
        return f"commits unread: {one_line(exc, 100)}"
    lines = out.splitlines()
    if not lines:
        return "no new commit"
    shown = ", ".join(
        f"`{one_line(x, 80).replace('`', '')}`" for x in lines[-SUBJECTS_SHOWN:]
    )
    of = f", the last {SUBJECTS_SHOWN}" if len(lines) > SUBJECTS_SHOWN else ""
    plural = "s" if len(lines) > 1 else ""
    return f"{len(lines)} commit{plural}{of} ({shown})"


def line(attempt, did, committed, also, reason):
    extra = "".join(f"; drain also {x}" for x in also)
    return f"- try {attempt} ({did}): {committed}{extra}; ended: {reason}"


def section(tries):
    """The comment's `What was tried` block, `""` when no try was recorded."""
    return "\n\nWhat was tried:\n" + "\n".join(tries) if tries else ""
