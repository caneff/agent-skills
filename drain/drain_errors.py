"""The exceptions `drain`'s steps raise. The contract: `drain/CONTRACT.md`."""

import dataclasses
import sys
from pathlib import Path

for _dir in ("drain", "implement-spec", "implement", "common"):
    sys.path.insert(0, str(Path(__file__).absolute().parent / ".." / _dir))

import frontier


class DrainError(Exception):
    """A step failed; the message is the reason handed to Chris."""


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
    was red at all (#2622). `head` is the PR head that ran, set by `check_merge` (#3143)."""

    head = None

    def __init__(self, message, on_main=(), only_pr=(), main_failed=False):
        super().__init__(message)
        self.on_main, self.only_pr = list(on_main), list(only_pr)
        self.main_failed = main_failed


@dataclasses.dataclass(frozen=True)
class Failure:
    """A failed bundle as drain's loop carries it; text is made only where it is posted or
    printed. `door`: a `DoorHold`, so the build did not fail and `record_bundle` ends the run
    of failures on it, as a merge does. `on_main`, `only_pr`, `main_failed`: what the stop
    line says of main, from a `SeamRed`."""

    text: str
    door: bool = False
    on_main: tuple = ()
    only_pr: tuple = ()
    main_failed: bool = False

    def __str__(self):
        return self.text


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


class VisualHold(Hold):
    """The visual check (#2087) would not let the PR merge: handed to Chris with its reason,
    never sent back to the worker, which cannot judge a screenshot either."""


class DrainStop(Exception):
    """The loop cannot go on, and no ticket is at fault."""


class ReadFailed(Exception):
    """`implement-dispatch` refused a bundle because a GitHub read failed (exit
    `READ_FAILED_EXIT`), which says nothing about the ticket: the bundle is passed
    over and tried again once another bundle has ended (#2133)."""


class TicketRefused(Exception):
    """A ticket drain does not start, for a reason that says nothing about the next one:
    `implement-dispatch` refused it (exit `TICKET_REFUSED_EXIT`), having claimed nothing, or
    drain found an open PR on its branch. It is passed over for the rest of the drain (#3210)."""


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
