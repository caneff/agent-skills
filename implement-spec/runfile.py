#!/usr/bin/env python3
"""One run's state, machine-readable, at `~/.cache/spec-run/<run-id>.json`:

    python3 implement-spec/runfile.py start    <run-id> --repo <checkout> [--slots <k>] [--controller <agent>]
    python3 implement-spec/runfile.py clump    <run-id> --tickets 901,902 --workspace <path> --agent <name> [--backend claude|agy] [--subagent-branch <name>]
    python3 implement-spec/runfile.py job      <run-id> --clump 901 --cores 8 | --none | --done
    python3 implement-spec/runfile.py land     <run-id> --clump 901 --sha <sha>
    python3 implement-spec/runfile.py close    <run-id> --clump 901 --reason <text>
    python3 implement-spec/runfile.py pr-up    <run-id> --clump 901 --pr 950 | --clear
    python3 implement-spec/runfile.py waive    <run-id> --ticket 902 --hold open-blocker --reason <text>
    python3 implement-spec/runfile.py hold     <run-id> --ticket 902 --reason <text>
    python3 implement-spec/runfile.py show     <run-id>
    python3 implement-spec/runfile.py resume   <run-id> --live a,b [--controller <agent>]
    python3 implement-spec/runfile.py resume   [--repo <checkout>]

It holds the run id, the slot budget, the controller's herdr agent name, the
**target repo** (the absolute path of the primary checkout of the repo the
run works on, which `loop.py dispatch` prints into every `implement-dispatch`
command and `counts.py --repo` is checked against), and one entry per
clump — its ticket list, its workspace, its worker's kind (a `herdr`
**pane** or a background **subagent**) and name (the herdr agent name, or the
subagent's agent id), and its squash sha once it lands — or, for a clump that
closed with no landing of its own, the reason it closed. It also holds the
**waivers**: per ticket, a ruling that dispatch goes past that ticket's
open-blocker hold (`implement-dispatch --run` reads it). The **holds** are the
reverse: per ticket, a ruling
that its clump is held off a slot while it overlaps a live workspace or an
earlier pick (`loop.py dispatch` reads it). `resume` reads it back and splits the
clumps against the agents that are alive: the live workers to re-announce the
controller to, the subagents to resume by message, the vanished ones to
reconcile by hand, the landings already banked, and the clumps closed with no
landing. `resume` with no run id is the session's own question after a
compaction or `claude --resume`, "which workers are mine": it reads every run
file of the repo, plain and spec run, and lists each unsettled subagent worker
with its agent id and state, which are the ones to resume by `SendMessage`.
Only the controller writes.

Why one file per run, why `~/.cache`, why the herdr agent name and why each
write replaces the file in one step: `references/run-file.md`, which is where
those reasons live rather than being restated here.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_records import (
    close,
    clump,
    hold,
    job,
    land,
    pr_up,
    read_dispositions,
    start,
    waive,
)
from run_schema import (
    AGENT_TREE_PREFIX,
    AGY,
    BACKENDS,
    CLAUDE,
    DEFAULT_SLOTS,
    SUBAGENT,
    WAIVABLE,
    RunFileError,
    named,
    worker_kind,
)
from run_store import (
    cache_root,
    checked_run_id,
    checkout_top,
    env_root,
    load,
    locked,
    path,
    run_files,
    save,
    target_repo,
)

__all__ = [
    "DEFAULT_SLOTS",
    "SUBAGENT",
    "WAIVABLE",
    "RunFileError",
    "cache_root",
    "checked_run_id",
    "checkout_top",
    "close",
    "clump",
    "env_root",
    "hold",
    "job",
    "land",
    "load",
    "main",
    "named",
    "path",
    "pr_up",
    "read_dispositions",
    "reconcile",
    "render",
    "render_resume",
    "resume",
    "run_files",
    "settled",
    "start",
    "target_repo",
    "waive",
    "worker_kind",
]

# ASCII digits, and no other kind. `str.isdigit()` is true for `²`, which
# `int()` then rejects with a traceback, and for `٩`, which `int()` accepts
# as 9 — so `٩01` would register a ticket the brief never named.
_TICKET = re.compile(r"[0-9]+\Z")


def agent_tree(run_id, agent, root=None):
    """The isolation worktree Claude Code made for subagent `agent` in the
    run's target repo. Refused when there is none, so an id typed wrong, or a
    pane worker's name, never registers a path that does not exist."""
    repo = target_repo(load(run_id, root))
    tree = Path(repo) / ".claude" / "worktrees" / f"{AGENT_TREE_PREFIX}{agent}"
    if not tree.is_dir():
        raise RunFileError(
            f"no worktree at {tree}: name a pane worker's with --workspace"
        )
    return str(tree)


def settled(entry):
    """A clump that has finished in this run, landed or closed: no worker
    to reach, no workspace holding files, no slot held."""
    return bool(entry.get("landed") or entry.get("closed"))


def reconcile(run, live_agents):
    """Split a run's clumps five ways against the agents that are alive:
    the live workers to re-announce to, the subagents to resume by message
    (herdr lists none, so `live_agents` says nothing about one), the vanished
    ones a controller has to reconcile by hand, the landings, and the clumps
    closed with no landing. A
    landed or closed clump is in neither working bucket however its worker
    looks — its slot is free and its outcome is final.
    """
    live = set(live_agents)
    announce, message, vanished, landed, closed = [], [], [], [], []
    for entry in run["clumps"]:
        if entry["landed"]:
            landed.append(entry)
        elif entry["closed"]:
            closed.append(entry)
        elif entry["kind"] == SUBAGENT:
            message.append(entry)
        elif entry["agent"] in live:
            announce.append(entry)
        else:
            vanished.append(entry)
    # A vanished clump counts against the budget with the live ones: its
    # worker may still be holding its tickets, so refilling its slot before
    # anyone has reconciled it puts a second worker in the same files. Only a
    # landing or a close frees a slot for certain.
    held = len(announce) + len(message) + len(vanished)
    return {
        "run_id": run["run_id"],
        "slots": run["slots"],
        "controller": run["controller"],
        "free": max(0, run["slots"] - held),
        "held": held,
        "announce": announce,
        "message": message,
        "vanished": vanished,
        "landed": landed,
        "closed": closed,
    }


def resume(run_id, live_agents, controller=None, root=None):
    """Read the run back and reconcile it against the live agents. Given the
    controller's current herdr agent name, record it: the address every live
    worker's brief carries is the one the restart just invalidated."""
    if controller is not None:
        named(controller, "herdr agent name")
    with locked(run_id, root):
        run = load(run_id, root)
        if controller is not None and controller != run["controller"]:
            run["controller"] = controller
            save(run, root)
    return reconcile(run, live_agents)


def session_workers(repo, root=None):
    """Every unsettled subagent worker of every run file whose target is
    `repo`, plain and slice, as `(run_id, clump)` pairs, plus the run files
    that could not be read: a run file this code refuses is reported, never
    skipped, because a skipped one reads as a worker that is not there."""
    workers, unreadable = [], []
    for target, run, error in run_files(root):
        if error is not None:
            unreadable.append(f"{target.name}: {error}")
            continue
        if run.get("repo") != repo:
            continue
        workers.extend(
            (run["run_id"], entry)
            for entry in run["clumps"]
            if entry["kind"] == SUBAGENT and not settled(entry)
        )
    return workers, unreadable


def render_session_workers(workers, unreadable):
    """The session's workers as a resumed controller reads them: one line per
    worker with its agent id, tickets, state and run, under the line that says
    how to wake them. An empty list says so, so silence is never the answer."""
    if not workers:
        lines = ["no unsettled subagent workers in this repo's run files"]
    else:
        lines = ["resume by `SendMessage` to the agent id:"]
        lines.extend(
            f"  subagent   {entry['agent']}  {tickets_of(entry)}  in flight  "
            f"{render_job(entry.get('job'))}  {render_pr_up(entry.get('pr_up'))}  "
            f"run {run_id}  {entry['workspace']}"
            for run_id, entry in workers
        )
    lines.extend(f"unreadable   {line}" for line in unreadable)
    return "\n".join(lines)


def render(run):
    """The run as the controller reads it back: one header line, one line per
    clump, landings marked with their sha and closes with their reason."""
    lines = [
        f"run {run['run_id']}  slots {run['slots']}  "
        f"controller {run['controller'] or '-'}  "
        f"repo {run.get('repo') or 'none recorded'}"
    ]
    for entry in run["clumps"]:
        state = (
            f"landed {entry['landed']}"
            if entry["landed"]
            else f"closed: {entry['closed']}"
            if entry["closed"]
            else "in flight"
        )
        lines.append(
            f"clump #{entry['tickets'][0]}  {tickets_of(entry)}  "
            f"{entry['kind']} {entry['agent']}  {entry['workspace']}  {state}  "
            f"{render_job(entry.get('job'))}  "
            f"{render_pr_up(entry.get('pr_up'))}"
        )
    lines.extend(
        f"waived #{w['ticket']}  {w['hold']}  {w['reason']}" for w in run["waivers"]
    )
    lines.extend(
        f"hold #{h['ticket']}  shared-file  {h['reason']}" for h in run["holds"]
    )
    return "\n".join(lines)


def render_job(record):
    """A clump's job state as a controller reads it back, including the state
    that is not a fact: nothing on record."""
    if record is None:
        return "job: not declared"
    if record["state"] == "running":
        return f"job: {record['cores']} cores"
    return "job: no parallel job" if record["state"] == "none" else "job: done"


def render_pr_up(pr):
    return f"PR #{pr} up" if pr is not None else "no PR up"


def tickets_of(entry):
    return ",".join(f"#{n}" for n in entry["tickets"])


def render_resume(state):
    """What resume owes the controller: the slot budget it recovered, the live
    workers to re-announce itself to, the subagents to resume by message, the
    vanished ones to reconcile by hand, the landings already banked, and the
    clumps closed with no landing."""
    lines = [
        f"run {state['run_id']}  slots {state['slots']}  "
        f"held {state['held']}  free {state['free']}  "
        f"controller {state['controller'] or '-'}"
    ]
    lines.extend(
        f"re-announce  {entry['agent']}  {tickets_of(entry)}  {entry['workspace']}"
        for entry in state["announce"]
    )
    if state["message"]:
        lines.append("resume by `SendMessage` to the agent id:")
    lines.extend(
        f"  subagent   {entry['agent']}  {tickets_of(entry)}  {entry['workspace']}"
        for entry in state["message"]
    )
    lines.extend(
        f"vanished     {entry['agent']}  {tickets_of(entry)}  {entry['workspace']}"
        for entry in state["vanished"]
    )
    lines.extend(
        f"landed       {entry['landed']}  {tickets_of(entry)}"
        for entry in state["landed"]
    )
    lines.extend(
        f"closed       {tickets_of(entry)}  {entry['closed']}"
        for entry in state["closed"]
    )
    return "\n".join(lines)


def parse_tickets(text):
    """`901,902` or `901 902`. ASCII digits only: `int()` reads `9_01` and
    `+901` as 901, and a run file that says 901 where the brief said `9_01` is
    a wrong answer rather than a lenient one."""
    parts = text.replace(",", " ").split()
    if not parts or not all(_TICKET.match(part) for part in parts):
        raise RunFileError(f"not a ticket list: {text!r}")
    return [int(part) for part in parts]


def main(argv):
    import argparse

    parser = argparse.ArgumentParser(
        prog="runfile.py",
        description="One run's state at ~/.cache/spec-run/<run-id>.json",
    )
    subs = parser.add_subparsers(dest="command", required=True)

    new = subs.add_parser("start", help="create the run file")
    new.add_argument("run_id")
    new.add_argument(
        "--slots",
        type=int,
        default=DEFAULT_SLOTS,
        help=f"slot budget, a positive integer (default {DEFAULT_SLOTS})",
    )
    new.add_argument("--controller", help="the controller's herdr agent name")
    new.add_argument(
        "--repo",
        required=True,
        help="the target repo's checkout; the absolute path of its "
        "primary checkout is recorded",
    )

    reg = subs.add_parser("clump", help="register or re-register a clump")
    reg.add_argument("run_id")
    reg.add_argument("--tickets", required=True, help="e.g. 901,902")
    reg.add_argument(
        "--workspace",
        help="omitted for a Claude subagent: <target repo>/.claude/worktrees/agent-<id>; required for --backend agy",
    )
    reg.add_argument(
        "--agent",
        required=True,
        help="the worker's herdr agent name, not its session name; a "
        "subagent's agent id, with its own worktree as --workspace",
    )
    reg.add_argument("--backend", choices=BACKENDS, default=CLAUDE)
    reg.add_argument(
        "--subagent-branch",
        help="initial subagent-* branch name (required for --backend agy)",
    )

    done = subs.add_parser("land", help="record a clump's squash sha")
    done.add_argument("run_id")
    done.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    done.add_argument("--sha", required=True)

    shut = subs.add_parser(
        "close", help="record a clump that closed with no landing of its own"
    )
    shut.add_argument("run_id")
    shut.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    shut.add_argument(
        "--reason",
        required=True,
        help="why, on one line: e.g. already fixed on main as #1202",
    )

    work = subs.add_parser("job", help="record a clump's parallel-job state")
    work.add_argument("run_id")
    work.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    size = work.add_mutually_exclusive_group(required=True)
    size.add_argument("--cores", type=int, help="cores of the job this worker has out")
    size.add_argument(
        "--none",
        action="store_true",
        help="the worker declared it launched no parallel job",
    )
    size.add_argument(
        "--done", action="store_true", help="the worker reports its job finished"
    )

    up = subs.add_parser("pr-up", help='record the PR a worker reported "PR up" on')
    up.add_argument("run_id")
    up.add_argument(
        "--clump", type=int, required=True, help="the clump's lowest ticket"
    )
    which = up.add_mutually_exclusive_group(required=True)
    which.add_argument("--pr", type=int)
    which.add_argument(
        "--clear",
        action="store_true",
        help='the controller handed findings back; the next "PR up" records it again',
    )

    past = subs.add_parser(
        "waive", help="record a ruling to dispatch past a hold on one ticket"
    )
    past.add_argument("run_id")
    past.add_argument("--ticket", type=int, required=True)
    past.add_argument("--hold", choices=WAIVABLE, required=True)
    past.add_argument("--reason", required=True, help="the ruling, on one line")

    ask = subs.add_parser(
        "hold", help="record a ruling that one ticket's clump waits on a shared file"
    )
    ask.add_argument("run_id")
    ask.add_argument("--ticket", type=int, required=True)
    ask.add_argument("--reason", required=True, help="the ruling, on one line")

    out = subs.add_parser("show", help="print the run file")
    out.add_argument("run_id")

    back = subs.add_parser("resume", help="reconcile against the live agents")
    back.add_argument(
        "run_id",
        nargs="?",
        help="omit to list this repo's unsettled subagent workers in every run file",
    )
    back.add_argument(
        "--repo", help="with no run id: the checkout to list (default: the cwd's)"
    )
    back.add_argument(
        "--live", default="", help="comma-separated herdr agent names that are alive"
    )
    back.add_argument("--controller", help="the controller's current name")

    args = parser.parse_args(argv[1:])
    # One seam per caller: in-process callers pass `root`, the CLI resolves the
    # environment once here and passes it down.
    root = env_root()
    try:
        if args.command == "start":
            print(
                render(start(args.run_id, args.slots, args.controller, root, args.repo))
            )
        elif args.command == "clump":
            if args.backend == AGY and not args.workspace:
                raise RunFileError("--backend agy requires --workspace <path>")
            ws = args.workspace or agent_tree(args.run_id, args.agent, root)
            print(
                render(
                    clump(
                        args.run_id,
                        parse_tickets(args.tickets),
                        ws,
                        args.agent,
                        root,
                        backend=args.backend,
                        subagent_branch=args.subagent_branch,
                    )
                )
            )
        elif args.command == "land":
            print(render(land(args.run_id, args.clump, args.sha, root)))
        elif args.command == "close":
            print(render(close(args.run_id, args.clump, args.reason, root)))
        elif args.command == "job":
            state = (
                "running" if args.cores is not None else "none" if args.none else "done"
            )
            print(render(job(args.run_id, args.clump, state, args.cores or 0, root)))
        elif args.command == "pr-up":
            print(render(pr_up(args.run_id, args.clump, args.pr, root)))
        elif args.command == "waive":
            print(render(waive(args.run_id, args.ticket, args.hold, args.reason, root)))
        elif args.command == "hold":
            print(render(hold(args.run_id, args.ticket, args.reason, root)))
        elif args.command == "show":
            print(render(load(args.run_id, root)))
        elif args.command == "resume" and args.run_id is None:
            if args.live or args.controller:
                raise RunFileError(
                    "resume with no run id lists the session's workers: --live and "
                    "--controller take a run id"
                )
            repo = checkout_top(args.repo or ".")
            print(render_session_workers(*session_workers(repo, root)))
        elif args.command == "resume":
            if args.repo:
                raise RunFileError(
                    "resume <run-id> reads that run's own target: --repo takes no run id"
                )
            live = args.live.replace(",", " ").split()
            print(render_resume(resume(args.run_id, live, args.controller, root)))
    except RunFileError as exc:
        print(f"runfile.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
