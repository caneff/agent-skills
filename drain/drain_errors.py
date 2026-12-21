"""The exceptions `drain`'s steps raise. The contract: `drain/CONTRACT.md`."""

import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import drain_shell
import frontier


class DrainError(Exception):
    """A step failed; the message is the reason handed to Chris."""


class MalformedParentError(DrainError):
    """A ticket's own parent declaration is malformed (`is_malformed_parent`): it is no
    slice of any spec. Any other `DrainError` from a parent read is a call that did not answer."""


def is_malformed_parent(exc):
    """Whether the `TrackerError` `exc`, from reading a ticket's parent, says the declaration
    is bad: one the parser cannot resolve, or one naming an issue that does not exist (gh's
    own `(HTTP 404)` marker, as `GhTracker.parent_link` reads it). Anything else is a call that
    did not answer."""
    return isinstance(exc, frontier.MalformedParent) or "(HTTP 404)" in str(exc)


class Conflict(DrainError):
    """The PR reads DIRTY at `head`: its worker gets one fix round, whatever try it is (#3072)."""

    def __init__(self, message, head):
        super().__init__(message)
        self.head = head


class SeamRed(DrainError):
    """The merge's command ran and exited non-zero. `on_main` names the failures already red on
    main, `only_pr` those red only on the PR; `main_failed` says main's run of the same command
    was red at all (#2622)."""

    def __init__(self, message, on_main=(), only_pr=(), main_failed=False):
        super().__init__(message)
        self.on_main, self.only_pr = list(on_main), list(only_pr)
        self.main_failed = main_failed


class SeamReason(str):
    """The hand-off reason of a `SeamRed`, carrying what the stop line says of main."""

    def __new__(cls, text, red):
        reason = super().__new__(cls, text)
        reason.on_main, reason.only_pr = red.on_main, red.only_pr
        reason.main_failed = red.main_failed
        return reason


class Deferred(Exception):
    """The seam exited `DEFER_EXIT`: the PR waits, open and queued, for a later pass (#2035).
    `line` is the seam's last output line; `view` is the PR, set by `check_merge`."""

    def __init__(self, line, view=None):
        super().__init__(line)
        self.line, self.view = line, view


class Hold(DrainError):
    """A failure the worker cannot fix: the PR goes to Chris at once, with no retry."""


class DoorHold(Hold):
    """The PR body does not call the change two-way (#2424): the merge is Chris's,
    as a `ready-for-human` ticket's is."""


class DoorReason(str):
    """The hand-off reason of a `DoorHold`. The build did not fail, so
    `record_bundle` ends the run of failures on it, as a merge does."""


class VisualHold(Hold):
    """The visual check (#2087) would not let the PR merge: handed to Chris with its reason,
    never sent back to the worker, which cannot judge a screenshot either."""


class Waiting(Exception):
    """A spec run idle with no PR whose open slices are all blocked: `blockers` are the tickets
    they wait on (#2317)."""

    def __init__(self, blockers):
        super().__init__(f"waiting on {drain_shell.refs(blockers)}")
        self.blockers = blockers


class DrainStop(Exception):
    """The loop cannot go on, and no ticket is at fault."""


class ReadFailed(Exception):
    """`implement-dispatch` refused a bundle because a GitHub read failed (exit
    `READ_FAILED_EXIT`), which says nothing about the ticket: the bundle is passed
    over and tried again once another bundle has ended (#2133)."""


class WorkerGone(DrainError):
    """The worker's herdr agent is gone and its build has no PR."""


class IdleAfterResume(DrainError):
    """A worker that will get no second try: still idle or blocked with no PR a grace
    after drain's one resume prompt, that prompt failing, or blocked with no PR past
    the grace (a prompt would be typed into a dialog it cannot answer)."""


class MixedBackend(Exception):
    """An in-flight ticket's `drain-<repo>-<anchor>` clump belongs to the other backend and
    has no open PR: pass over leaving its claim intact, never hand to Chris."""

    def __init__(self, owner):
        self.owner = owner
        super().__init__(f"in-progress under --backend {owner} with no open PR")
