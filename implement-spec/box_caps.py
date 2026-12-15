#!/usr/bin/env python3
"""The box's caps and the arithmetic over them: whether the box has room for
more workers. Nothing here measures anything: the caller passes the counts,
which `agents.py` takes. `loop.py box` is the CLI over the two.

Why each rule reads the way it does: `references/loop.md`.
"""

import argparse

# The box's two caps, from `flow/claude/OPERATIONS.md`, which is
# their source: this is the one place in the repo that holds the numbers, and
# the prose says what `loop.py box` enforces rather than restating them.
PROCESS_CAP = 28
# A slot's peak, not its steady state: the worker plus the three review axes
# `/multi-axis-code-review` runs at once.
# A slot charged at 1 while it peaks higher is how three slots put 20 processes
# on a box the check had read as 15. The one place the multiplier is
# stated: `box_check` and the status line both read it here.
SLOT_PEAK_PROCESSES = 4
VM_BUDGET_GB = 24

UNSTATED_COUNTER = "count supplied by the caller"


def projected_processes(processes, workers, live):
    """(reserve, projected): the one place the peak arithmetic lives, read by
    the gate and by the status line so they cannot disagree."""
    reserve = live * (SLOT_PEAK_PROCESSES - 1)
    return reserve, processes + reserve + workers * SLOT_PEAK_PROCESSES


def box_check(processes, committed_gb, workers=1, counter=UNSTATED_COUNTER, live=0):
    """Whether the box has room for one more worker, and every reason it does
    not.

    `processes` is the agent processes on the box — Claude sessions, not OS
    processes, and not only this run's. The cap is Chris's "no more than 28
    cores TOTAL" on a box shared with other agents, so a dispatch that fits
    this run's own count can still be the 29th agent on the machine, while
    the ~190 OS processes of an idle box are not what it counts.
    `workers` is how many this tick would start: three picks are three
    processes and three `ulimit -v` caps, so asking about one more worker
    passes a tick that starts three.

    Each new worker is charged at its **peak**, `SLOT_PEAK_PROCESSES`, and
    each of the `live` workers already running keeps the headroom between
    the one process it holds now and that peak: its review fan-out is a
    schedule the controller does not see. A live worker mid-fan-out is
    already in `processes`, so this over-reserves by what it is running now;
    an early refusal is the safe error, a dispatch into a peak is not.
    """
    refusals = []
    reserve, projected = projected_processes(processes, workers, live)
    if projected > PROCESS_CAP:
        refusals.append(
            f"{processes} agent processes on the box already ({counter}), "
            f"plus {reserve} of review fan-out headroom for {live} live "
            f"workers, plus {workers} new at a peak of "
            f"{SLOT_PEAK_PROCESSES} each would pass the cap of "
            f"{PROCESS_CAP}, which "
            "counts agent processes — Claude sessions, subagents included "
            "— not OS processes"
        )
    if committed_gb > VM_BUDGET_GB:
        refusals.append(
            f"{committed_gb} GB of ulimit -v caps committed is over the "
            f"~{VM_BUDGET_GB} GB budget"
        )
    return {"ok": not refusals, "refusals": refusals}


def box_room(processes, committed_gb, want, counter=UNSTATED_COUNTER, live=0):
    """How many of `want` workers the box has room for, and the refusals if
    that is none. Fewer than asked is the normal answer on a shared box, and
    holding the extra slots empty is the point."""
    for workers in range(want, 0, -1):
        verdict = box_check(processes, committed_gb, workers, counter, live)
        if verdict["ok"]:
            return workers, []
    return 0, box_check(processes, committed_gb, 1, counter, live)["refusals"]


def render_peak(count, live, room, working=None, unlisted=None):
    """The peak arithmetic as a controller's status line carries it: the
    measured count, what each live worker may still add, and the workers
    the box can take at their peak. `working`/`unlisted` print the split
    beside it, when both are given, so a controller can see how many of the
    count are herdr-listed working panes versus unlisted claude pids (a
    subagent or headless run herdr does not pane-list)."""
    reserve, projected = projected_processes(count, room, live)
    split = (
        f" ({working} working, {unlisted} unlisted)"
        if working is not None and unlisted is not None
        else ""
    )
    return (
        f"peak: {count} agent processes measured{split}, {live} live "
        f"{'worker' if live == 1 else 'workers'} holding {reserve} of "
        f"fan-out headroom, cap {PROCESS_CAP} — {room} more at "
        f"{SLOT_PEAK_PROCESSES} each projects {projected}"
    )


def live_count(text):
    """A `--live` count: negative would subtract reserve and disarm the gate,
    the same typo `process_count` refuses."""
    count = int(text)
    if count < 0:
        raise argparse.ArgumentTypeError(
            f"--live {count} is negative; give the live workers you counted, 0 or more"
        )
    return count
