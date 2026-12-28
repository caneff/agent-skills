#!/usr/bin/env python3
"""One run's state, machine-readable, at `~/.cache/spec-run/<run-id>.json`:

    python3 implement-spec/runfile.py start    <run-id> --repo <checkout>
    python3 implement-spec/runfile.py clump    <run-id> --tickets 901,902 --workspace <path> --agent <name> [--backend claude|agy] [--subagent-branch <name>]
    python3 implement-spec/runfile.py job      <run-id> --clump 901 --cores 8 | --none | --done
    python3 implement-spec/runfile.py land     <run-id> --clump 901 --sha <sha>
    python3 implement-spec/runfile.py close    <run-id> --clump 901 --reason <text>
    python3 implement-spec/runfile.py pr-up    <run-id> --clump 901 --pr 950 | --clear
    python3 implement-spec/runfile.py waive    <run-id> --ticket 902 --hold open-blocker --reason <text>
    python3 implement-spec/runfile.py show     <run-id>
    python3 implement-spec/runfile.py resume   [--repo <checkout>]

It holds the run id, the **target repo**
(the absolute path of the primary checkout of the repo the run works on), and
one entry per clump — its ticket list, its workspace, its worker's kind (a
`herdr` **pane** or a background **subagent**) and name (the herdr agent name,
or the subagent's agent id), and its squash sha once it lands — or, for a clump
that closed with no landing of its own, the reason it closed. It also holds the
**waivers**: per ticket, a ruling that dispatch goes past that ticket's
open-blocker hold (`implement-dispatch --run` reads it). `resume` is the
session's own question after a compaction or `claude --resume`, "which workers
are mine": it reads every run file of the repo, plain and spec run, and lists
each unsettled subagent worker with its agent id and state, which are the ones
to resume by `SendMessage`. Only the controller writes.

Why one file per run, why `~/.cache`, why the herdr agent name and why each
write replaces the file in one step: `references/run-file.md`, which is where
those reasons live rather than being restated here.
"""

import contextlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_records import (
    close,
    clump,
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
    clumps_of,
    load,
    path,
    run_files,
    target_repo,
)

__all__ = [
    "SUBAGENT",
    "WAIVABLE",
    "RunFileError",
    "cache_root",
    "checked_run_id",
    "checkout_top",
    "close",
    "clump",
    "clumps_of",
    "job",
    "land",
    "load",
    "main",
    "named",
    "path",
    "pr_up",
    "read_dispositions",
    "render",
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
    to reach, no workspace holding files."""
    return bool(entry.get("landed") or entry.get("closed"))


def session_workers(repo, root=None, slug=None):
    """`(workers, unreadable, unowned)`: `(run id, clump)` for every unsettled
    subagent clump of `repo`'s run files, a line for each broken file that is or
    may be `repo`'s, and a line for each other broken file whose owner cannot be
    told. Another repo's broken file is not reported. `slug` is the repo's
    `owner__name`, for a caller that knows it. `root` is for a test: the module
    finds its own."""
    workers, unreadable, unowned = [], [], []
    for target, run, error in run_files(root):
        if error is not None:
            owned = owned_by(target, repo, slug)
            line = f"{target.name}: {error}"
            if owned:
                unreadable.append(line)
            elif owned is None:
                # only a run file has a lock beside it, so a locked one may be ours
                locked_one = Path(f"{target}.lock").exists()
                (unreadable if locked_one else unowned).append(line)
            continue
        if run.get("repo") != repo:
            continue
        workers.extend(
            (run["run_id"], entry)
            for entry in run["clumps"]
            if entry["kind"] == SUBAGENT and not settled(entry)
        )
    return workers, unreadable, unowned


def owned_by(target, repo, slug=None):
    """Whether the broken run file at `target` is `repo`'s: True, False, or None
    when it cannot be told. It is read by the `repo` it names, else by the
    worktrees its clumps name, else by the `slug` in a drain run's file name."""
    told = told_by_content(target, repo)
    drains = re.fullmatch(r"drain-(.+__.+)-[0-9]+", target.stem)
    if told is None and slug and drains:
        return drains[1] == slug
    return told


def told_by_content(target, repo):
    """`owned_by`'s answer from what the file holds, torn or not."""
    try:
        text = target.read_text(errors="replace")
    except OSError:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        pass
    else:
        named_repo = data.get("repo") if isinstance(data, dict) else None
        return named_repo == repo if isinstance(named_repo, str) else None
    repos = _strings_of("repo", text)
    if repos:
        return repo in repos
    trees = [t for t in _strings_of("workspace", text) if "/.claude/worktrees/" in t]
    if trees:
        return any(t.startswith(f"{repo}/.claude/worktrees/") for t in trees)
    return None


def _strings_of(key, text):
    """Every whole string value of `key` in the JSON `text`, torn or not."""
    found = re.findall(rf'"{key}"\s*:\s*("(?:[^"\\\n]|\\.)*")', text)
    values = []
    for literal in found:
        with contextlib.suppress(ValueError):
            values.append(json.loads(literal))
    return values


def render_session_workers(workers, unreadable, unowned):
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
    lines.extend(f"owner unknown   {line}" for line in unowned)
    return "\n".join(lines)


def render(run):
    """The run as the controller reads it back: one header line, one line per
    clump, landings marked with their sha and closes with their reason."""
    lines = [f"run {run['run_id']}  repo {run.get('repo') or 'none recorded'}"]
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
    return "\n".join(lines)


def render_job(record):
    if record is None:
        return "job: not declared"
    if record["state"] == "running":
        return f"job: {record['cores']} cores"
    return "job: no parallel job" if record["state"] == "none" else "job: done"


def render_pr_up(pr):
    return f"PR #{pr} up" if pr is not None else "no PR up"


def tickets_of(entry):
    return ",".join(f"#{n}" for n in entry["tickets"])


def parse_tickets(text):
    """`901,902` or `901 902`. ASCII digits only: `int()` reads `9_01` and
    `+901` as 901, a ticket the brief never named."""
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

    out = subs.add_parser("show", help="print the run file")
    out.add_argument("run_id")

    back = subs.add_parser(
        "resume", help="list this repo's unsettled subagent workers in every run file"
    )
    back.add_argument("--repo", help="the checkout to list (default: the cwd's)")

    args = parser.parse_args(argv[1:])
    try:
        if args.command == "start":
            print(render(start(args.run_id, repo=args.repo)))
        elif args.command == "clump":
            if args.backend == AGY and not args.workspace:
                raise RunFileError("--backend agy requires --workspace <path>")
            ws = args.workspace or agent_tree(args.run_id, args.agent)
            print(
                render(
                    clump(
                        args.run_id,
                        parse_tickets(args.tickets),
                        ws,
                        args.agent,
                        backend=args.backend,
                        subagent_branch=args.subagent_branch,
                    )
                )
            )
        elif args.command == "land":
            print(render(land(args.run_id, args.clump, args.sha)))
        elif args.command == "close":
            print(render(close(args.run_id, args.clump, args.reason)))
        elif args.command == "job":
            state = (
                "running" if args.cores is not None else "none" if args.none else "done"
            )
            print(render(job(args.run_id, args.clump, state, args.cores or 0)))
        elif args.command == "pr-up":
            print(render(pr_up(args.run_id, args.clump, args.pr)))
        elif args.command == "waive":
            print(render(waive(args.run_id, args.ticket, args.hold, args.reason)))
        elif args.command == "show":
            print(render(load(args.run_id)))
        elif args.command == "resume":
            repo = checkout_top(args.repo or ".")
            print(render_session_workers(*session_workers(repo)))
    except RunFileError as exc:
        print(f"runfile.py: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
