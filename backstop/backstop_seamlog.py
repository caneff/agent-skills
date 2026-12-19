"""What a night reads off the seam's log besides its outcome: the CPU budget,
always-on and time budget lines, and the count of nights not judged.
`seam_report` is the way in."""

import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from backstop_core import repo_slug, seam_log
from scratch_run import one_line

# `tests/all.sh` marks a suite that passed over its CPU budget on its PASS
# line; that line is the whole interface.
_OVER_BUDGET = re.compile(
    r"^PASS (\S.*?) \(([0-9.]+)s cpu, over its ([0-9.]+)s budget\)$"
)


def over_budget(log):
    """`[(suite, cpu, budget)]` the seam's PASS lines in `log` mark as over
    their CPU budget. An unreadable log names none: a green night is not
    held back by it."""
    try:
        with log.open(errors="replace") as f:
            return [
                m.groups() for m in map(_OVER_BUDGET.match, f.read().splitlines()) if m
            ]
    except OSError:
        return []


# `tests/all.sh` prints the always-on word count on every run (#2016); an
# overrun is read from that line.
_ALWAYS_ON = re.compile(
    r"^always-on: total (\d+) words(?:, incomplete: .*)?, over its budget of (\d+)$"
)


def always_on_overrun(log):
    """`(words, budget)` when the seam's always-on line in `log` says the count
    is over its budget, else None. An unreadable log or a missing line names
    none: the count is a report, never a reason to hold a night back."""
    try:
        with log.open(errors="replace") as f:
            for m in map(_ALWAYS_ON.match, f.read().splitlines()):
                if m:
                    return m.groups()
    except OSError:
        pass
    return None


def always_on_uncounted(log):
    """Whether the seam's log says `tests/all.sh` could not take the always-on
    count: a count that was never taken is not one under budget."""
    try:
        with log.open(errors="replace") as f:
            return any(
                l.startswith("always-on: not counted") for l in f.read().splitlines()
            )
    except OSError:
        return False


# `tests/all.sh` prints its time-budget verdict on a full run that passed
# (#2071); a loaded box is not judged (Chris's ruling on #2071).
_TIME_BUDGET = re.compile(r"^time budget: (.*)$")


def time_budget_line(log):
    """The verdict on the seam's `time budget:` line in `log`, or None when
    there is none or the log cannot be read: a repo whose seam has no budget
    prints none, so a missing line counts nothing."""
    try:
        with log.open(errors="replace") as f:
            for m in map(_TIME_BUDGET.match, f.read().splitlines()):
                if m:
                    return m.group(1)
    except OSError:
        pass
    return None


def unjudged_path(ctx):
    return ctx.log_dir / f"time-budget-unjudged-{repo_slug(ctx)}"


def count_unjudged(ctx, verdict):
    """The nights in a row, this one included, the time budget was not judged:
    0 after a judged night, which resets the count. A record that cannot be
    read restarts the count at this night and says so on stderr."""
    path = unjudged_path(ctx)
    if not verdict.startswith("NOT JUDGED"):
        count = 0
    else:
        try:
            with path.open() as f:
                count = int(f.read().strip()) + 1
        except FileNotFoundError:
            count = 1
        except (OSError, ValueError) as exc:
            print(
                f"backstop.py: {path} unreadable, the not-judged count restarts: "
                f"{one_line(exc, 200)}",
                file=sys.stderr,
            )
            count = 1
    with path.open("w") as f:
        f.write(f"{count}\n")
    return count


class SeamReport(
    collections.namedtuple("SeamReport", "ctx over words uncounted verdict")
):
    """What one night's seam log says. `over`, `words` and `verdict` are
    `over_budget`, `always_on_overrun` and `time_budget_line`; `uncounted` is
    `always_on_uncounted`, False when there is an overrun."""

    def record_unjudged(self):
        """`(nights, why)` when the time budget has not been judged that many
        nights in a row, else None. It writes the count, so a green night
        calls it once and no other night calls it; a log with no `time budget:` line leaves the count."""
        if self.verdict is None:
            return None
        nights = count_unjudged(self.ctx, self.verdict)
        return (nights, self.verdict.removeprefix("NOT JUDGED: ")) if nights else None


def seam_report(ctx, *, read_log):
    """The `SeamReport` of `ctx`'s seam log. `read_log` False is a night whose
    seam did not run here to green or red, so the log on disk is not tonight's
    result: nothing is read."""
    if not read_log:
        return SeamReport(ctx, [], None, False, None)
    log = seam_log(ctx)
    words = always_on_overrun(log)
    return SeamReport(
        ctx,
        over_budget(log),
        words,
        words is None and always_on_uncounted(log),
        time_budget_line(log),
    )
