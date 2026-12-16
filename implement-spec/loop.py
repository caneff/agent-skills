#!/usr/bin/env python3
"""The run loop's mechanical steps, so the prose (`implement-spec/SKILL.md`
§ The loop) has a reader behind it instead of a rule a controller applies from
memory:

    python3 implement-spec/loop.py seat
    python3 implement-spec/loop.py box [--processes <n>] --committed-gb <g>
    python3 implement-spec/loop.py sweep --run <run-id> | --workers <clumps.json>
    python3 implement-spec/loop.py dispatch ... [--start pane|subagent]   (`start.py`)
    python3 implement-spec/loop.py pr-check <run-id> --clump <n> --pr <n>   (`pr_check.py`)
    python3 implement-spec/loop.py tail <run-id> --clump <n> --sha <sha>    (`tail.py`)

The judgment steps stay in the skill. What lives here is what a run got wrong
by hand: which clumps are dispatchable once the live workspaces are excluded,
whether a landing was a hub landing, whether the box has room for one more
worker, which live slots still have a pane behind them, how many free slots a
declared parallel job leaves, and which live workers a resumed controller owes
a message. The counting and the herdr probe behind `box`, `dispatch` and
`sweep` live in `agents.py`, and the box's caps in `box_caps.py`.

The hold rules live in `holds.py`, the seat and core-room rules in
`seat_box.py`, a landing's tail in `landing.py`, the sweep in `sweep_view.py`
and what `dispatch` reads and prints in `dispatch_view.py`. This file is the
parser, the handlers and `main`.
Why each rule reads the way it does: `references/loop.md`.
"""

import argparse
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))

import agents
import box_caps
import closure as closure_mod
import runfile
from dispatch_view import (
    load_run,
    read_clumps,
    render_dispatch,
    run_target,
    with_run_jobs,
    with_workspace_diffs,
    without_claimed,
)
from holds import LoopError, frontier, hub_landing, hubs, picks
from landing import cleanup_ready, landing_steps
from pr_check import cmd_pr_check
from seat_box import core_room, git, render_cores, seat
from start import PANE, SUBAGENT, start_picks
from sweep_view import SWEEP_BUDGET, render_sweep, sweep
from tail import cmd_tail


def cmd_seat(args):
    print(seat(git))
    return 0


def cmd_box(args):
    count, counter, _working, _unlisted = agents.agent_count(args)
    verdict = box_caps.box_check(
        count, args.committed_gb, counter=counter, live=args.live
    )
    if not verdict["ok"]:
        for refusal in verdict["refusals"]:
            print(f"loop.py: {refusal}", file=sys.stderr)
        return 1
    print("box ok")
    return 0


def cmd_dispatch(args):
    """`dispatch`: callable on its own with the parsed arguments, so a test
    builds a namespace and calls it without the parser (#1769). Returns the
    exit status; a refusal raises `LoopError` or returns 1."""
    candidates = read_clumps(args.candidates)
    in_flight = read_clumps(args.in_flight, live=True)
    root = runfile.env_root()
    run = load_run(args.run, root)
    repo = run_target(run)
    total = closure_mod.source_total(repo)
    if total is None:
        print(
            "closure cap: not applied — could not count the tracked source "
            f"files of {repo}"
        )
    else:
        candidates, notes = closure_mod.cap_closures(candidates, total)
        in_flight, live_notes = closure_mod.cap_closures(in_flight, total)
        for note in notes + live_notes:
            print(note)
    in_flight = with_run_jobs(in_flight, run)
    candidates, landed, busy = without_claimed(candidates, run)
    for lowest in landed:
        print(f"landed #{lowest}: skipped")
    for lowest in busy:
        print(f"in flight #{lowest}: skipped")
    if args.no_workspace_diff:
        # Said, not silent: this run's exclusion reads only the named
        # closures, and its output must not read like one that also
        # read each workspace's diff.
        print(
            "workspace diff: SKIPPED (--no-workspace-diff) — "
            "in-flight closures are the named files only"
        )
    else:
        in_flight = with_workspace_diffs(in_flight)
    free = max(args.free, 0)
    holds = {h["ticket"]: h["reason"] for h in run["holds"]}
    # Measured before any early return: a broken herdr or `ps` must
    # refuse here too, not hide behind "nothing to dispatch".
    count, counter, working, unlisted = agents.agent_count(args)
    # A landed clump awaiting cleanup, or one closed with no landing,
    # is not a live worker: it is filtered out before the core
    # accounting, the peak live count, and the frontier all see it,
    # so a run file that sets `landed` without ever clearing `job`
    # reads as a freed slot instead of refusing the whole tick on a
    # job record that will never be recorded — and its dead workspace
    # (the change is on `main`; the next worker branches from there)
    # never blocks a candidate sharing its closure.
    unsettled = [c for c in in_flight if not runfile.settled(c)]
    cores = core_room(free, unsettled)
    cores_line = render_cores(cores, free)
    if cores_line:
        print(cores_line)
    if cores["room"] == 0 and free:
        # The declared jobs hold every free slot. Said here rather
        # than left to the box check, whose refusal would name a
        # process cap that is not what is holding the slot — and with
        # the held-clump lines, which a controller reads to see which
        # live workspace holds which candidate whatever stopped the
        # dispatch.
        print("nothing to dispatch: every free slot is held by a declared job")
        held = frontier(candidates, unsettled, holds)["held"]
        print(render_dispatch([], held, args.run, repo))
        return 0
    live = len(unsettled)
    room, refusals = box_caps.box_room(
        count, args.committed_gb, cores["room"], counter, live
    )
    if refusals:
        for refusal in refusals:
            print(f"loop.py: {refusal}", file=sys.stderr)
        return 1
    print(box_caps.render_peak(count, live, room, working, unlisted))
    state = frontier(candidates, unsettled, holds)
    picked, notes = picks(state, room, holds)
    lines = render_dispatch(picked, state["held"] + notes, args.run, repo)
    if room < cores["room"]:
        lines = f"box: room for {room} of {cores['room']}\n{lines}"
    print(lines)
    if args.start and picked:
        sys.stdout.flush()
        return start_picks(picked, args.run, repo, args.start, root)
    return 0


def cmd_landing(args):
    if args.clump < 1:
        raise LoopError(f"not a ticket number: {args.clump}")
    if not args.agent.strip():
        raise LoopError(
            "no agent named — the refusal's whole job is to name the "
            "worker that is owed an answer"
        )
    clump = {"tickets": [args.clump], "agent": args.agent}
    owed = [
        step
        for step in landing_steps(clump, args.outstanding)
        if step["step"] == "answer"
    ]
    if owed:
        # The answers, and a refusal saying they are the whole list.
        # `merge` and `cleanup` are not printed here: an exit code
        # refuses, a printed step list does not, and anything reading
        # this list would be handed `cleanup` on the one path where
        # running it closes the pane the answer is owed on.
        print(
            f"refused: {len(owed)} answer"
            f"{'' if len(owed) == 1 else 's'} owed before cleanup"
        )
        for step in owed:
            print(f"answer    {step['agent']}  {step['question']}")
    else:
        for step in landing_steps(clump, args.outstanding):
            print(step["step"])
    cleanup_ready(clump, args.outstanding)
    return 0


def cmd_sweep(args):
    # Checked once, before any probe: without it every slot reads
    # `unreachable`, which is a dead roster and a missing tool telling
    # the same story — and § Parking would park the run on it.
    if shutil.which("herdr") is None:
        raise LoopError(
            "herdr is not on PATH, so the sweep has nothing to ask — "
            "this is a broken controller box, not a roster of dead "
            "workers"
        )
    budget = float(os.environ.get("SPEC_RUN_SWEEP_BUDGET") or SWEEP_BUDGET)
    if args.run:
        workers = load_run(args.run, runfile.env_root())["clumps"]
    else:
        workers = read_clumps(args.workers, closure=False)
        # The run file fills in a clump's kind; a hand-written list is read the same way.
        for c in workers:
            if "kind" not in c and isinstance(c.get("workspace"), str):
                c["kind"] = runfile.worker_kind(c["workspace"], c.get("agent") or "")
    print(
        render_sweep(
            sweep(workers, agents.herdr_get, budget=budget, jobs=agents.live_jobs)
        )
    )
    return 0


def cmd_hub(args):
    landed = [p for p in args.landed.replace(",", " ").split() if p]
    hub_files = hubs(read_clumps(args.candidates))
    if hub_landing(landed, hub_files):
        print(
            "re-explore: this landing touched "
            + ", ".join(sorted(set(landed) & hub_files))
        )
    else:
        print(
            "no hub touched: re-resolve the next clump's own "
            "closure, one hop, and dispatch"
        )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="loop.py",
        description=(
            "The run loop's mechanical steps. Sending is SendMessage, which "
            "the controller calls itself — and so is `landing`'s answer "
            "step, which is why `landing` reports what is owed and gates "
            "cleanup rather than answering anything."
        ),
    )
    subs = parser.add_subparsers(dest="command", required=True)
    agent_help = (
        "Override for the agent count this run's cap check reads "
        "(Claude sessions, subagents included), not OS processes; "
        "never `ps | wc -l`. Default: "
        + agents.HERDR_COUNTER
        + ", falling back to "
        + agents.AGENT_COUNTER
        + " only when herdr cannot answer."
    )
    subs.add_parser(
        "seat", help="refuse unless this is a controller's seat"
    ).set_defaults(func=cmd_seat)
    box = subs.add_parser("box", help="room on the box for one more worker")
    box.add_argument("--processes", type=agents.process_count, help=agent_help)
    box.add_argument("--committed-gb", type=float, required=True)
    box.add_argument(
        "--live",
        type=agents.live_count,
        required=True,
        help="workers already running, each held at its peak; "
        "0 is a count you took, not a default",
    )
    box.set_defaults(func=cmd_box)
    dispatch = subs.add_parser("dispatch", help="which clumps go into the free slots")
    dispatch.add_argument("--candidates", required=True)
    dispatch.add_argument(
        "--in-flight",
        required=True,
        help="the live clumps file; an empty list says no "
        "worker is live, an omitted one is refused",
    )
    dispatch.add_argument(
        "--run",
        required=True,
        help="the run id: each in-flight clump's job "
        "record is read from that run file, by the "
        "clump's lowest ticket; a `job` field in "
        "--in-flight is ignored. Required: an "
        "optional run id is the one a controller "
        "forgets",
    )
    dispatch.add_argument("--free", type=int, required=True)
    dispatch.add_argument(
        "--start",
        choices=(PANE, SUBAGENT),
        help="also run each pick's implement-dispatch: `pane` registers the "
        "worker in the run file, `subagent` prepares the slice and prints its "
        "prompt",
    )
    dispatch.add_argument(
        "--no-workspace-diff",
        action="store_true",
        help="skip reading each in-flight workspace's git "
        "diff into its closure (#1212). For fixtures "
        "whose workspaces are not real checkouts; a "
        "controller never passes it",
    )
    # Measured when omitted, so the box check cannot be skipped by a
    # controller who does not know what number to pass.
    dispatch.add_argument("--processes", type=agents.process_count, help=agent_help)
    dispatch.add_argument("--committed-gb", type=float, required=True)
    dispatch.set_defaults(func=cmd_dispatch)
    sweep_cmd = subs.add_parser(
        "sweep", help="one herdr probe per live slot, the backstop under the wake"
    )
    roster = sweep_cmd.add_mutually_exclusive_group(required=True)
    roster.add_argument(
        "--run", help="the run id; its clumps are read from the run file"
    )
    roster.add_argument(
        "--workers", help="the run's clumps, as the run file holds them"
    )
    sweep_cmd.set_defaults(func=cmd_sweep)
    hub = subs.add_parser("hub", help="whether a landing asks for full re-exploration")
    hub.add_argument("--candidates", required=True)
    hub.add_argument(
        "--landed",
        required=True,
        help="comma-separated paths the landing's diff touched",
    )
    hub.set_defaults(func=cmd_hub)
    landing = subs.add_parser(
        "landing", help="a landing's tail, and whether cleanup may run yet"
    )
    landing.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    landing.add_argument("--agent", required=True, help="the worker's herdr agent name")
    landing.add_argument(
        "--outstanding",
        action="append",
        default=[],
        help="a worker question still unanswered; repeatable",
    )
    landing.set_defaults(func=cmd_landing)
    tail = subs.add_parser(
        "tail",
        help="a merged slice: cleanup, the run file's landing, hub and frontier",
    )
    tail.add_argument("run", help="the run id")
    tail.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    tail.add_argument("--sha", required=True, help="the merge commit sha")
    # One of the two is required: an omitted flag must not read as "no
    # question is owed".
    owed = tail.add_mutually_exclusive_group(required=True)
    owed.add_argument(
        "--outstanding",
        action="append",
        help="a worker question still unanswered; repeatable",
    )
    owed.add_argument(
        "--no-outstanding",
        dest="outstanding",
        action="store_const",
        const=[],
        help="every question this worker asked is answered",
    )
    tail.set_defaults(func=cmd_tail)
    check = subs.add_parser(
        "pr-check", help='the mechanical checks on a "PR up", one verdict each'
    )
    check.add_argument("run", help="the run id")
    check.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    check.add_argument("--pr", type=int, required=True)
    check.add_argument(
        "--seam-run-at", help="the sha on the report's `Seam run at:` line"
    )
    check.set_defaults(func=cmd_pr_check)
    return parser


def run(argv):
    """Parse `argv` and run the subcommand's handler (`set_defaults(func=...)`),
    turning a `LoopError` into a refusal on stderr."""
    args = build_parser().parse_args(argv[1:])
    try:
        return args.func(args)
    except (LoopError, agents.AgentError) as exc:
        print(f"loop.py: {exc}", file=sys.stderr)
        return 1


def main(argv):
    """`run`, plus the reader that closed early.

    A pipe makes stdout block-buffered, so `loop.py landing ... | head -1`
    usually breaks at the flush — which the interpreter does after `run` has
    returned, where no handler inside it can reach. Past the buffer it
    breaks inside `run` instead, on a `print`. Both are the same dead
    reader, so both are handled here, and pointing the fd at /dev/null keeps
    the interpreter's own exit-time flush off the dead pipe, where it would
    print the traceback this module promises never to print.

    The status is whatever `run` decided — stderr is a different fd, and a
    refusal printed there arrived whatever happened to stdout — or, when
    `run` never got to decide, the refusing one: a command whose output
    nobody read cleared nothing, and a caller reading the exit code must not
    take a dead pipe for permission.
    """
    status = 1
    try:
        status = run(argv)
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv))
