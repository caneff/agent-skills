#!/usr/bin/env python3
"""Pass one of performance: a recorded test run and the source in, findings
rows out.

A recording is a durations JSON (`--durations`, shape in `fixtures/durations.json`) or
a recording directory (`--recording`): the `junit.xml` a suite run wrote and the
`run.json` stamp `--record` wrote around it.

This module never times a test: it reads a recording, and a test with no
`seconds` number emits no finding. A recording carries the 1-minute load it was
taken under and is refused above `MAX_LOAD`; one with no load is refused, never
filled with the current load. Inside an all-audits sweep it must carry this
sweep's id, so a file from an earlier sweep is never read as this one's;
outside a sweep it must be under `MAX_AGE` seconds old.

Tool latency and shipped runtime run under `--time`, never from a recording.

Every row is `bucket: unsure`; the judgment pass (SKILL.md) assigns the
bucket. An input that cannot be read, or a lens that measured nothing, raises
`DurationsFailed`, never an empty list.

This file is the command line; the lenses live in `perf_cost` (with
`perf_record`), `perf_patterns` and `perf_timing`, the shared names in
`perf_base`.
"""

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

# Appended: `all-audits/sweep_numbers.py` loads this file by path, and this
# directory ahead of its own would shadow its same-named test modules.
sys.path.append(str(Path(__file__).resolve().parent))
from perf_base import (
    MAX_LOAD,
    DurationsFailed,
    LoadTooHigh,
    check_load,
    lens_not_run,
)
from perf_cost import run_audit
from perf_patterns import pattern_rows
from perf_record import WAIT_SECONDS, read_recording, record, sweep_id
from perf_timing import (
    repo_name,
    run_timing_script_in,
    runtime_rows,
    tool_rows,
)

RUNS = 5


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"audit.py: {message}", file=sys.stderr)
        sys.exit(1)


def _positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"{value} is not a positive count")
    return value


def _parser():
    p = _Parser(prog="audit.py", description="performance pass one")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-load", action="store_true", help="refuse above MAX_LOAD")
    mode.add_argument("--run", metavar="REPO", help="test cost and code patterns")
    mode.add_argument("--time", metavar="REPO", help="tool latency and shipped runtime")
    mode.add_argument(
        "--record", metavar="DIR", help="run a suite and stamp DIR/run.json"
    )
    src = p.add_mutually_exclusive_group()
    src.add_argument("--durations", metavar="JSON", help="a durations recording")
    src.add_argument(
        "--recording", metavar="DIR", help="a directory `--record` stamped"
    )
    src.add_argument(
        "--no-recording", metavar="WHY", help="no recording exists: say why"
    )
    p.add_argument(
        "--sweep", metavar="MANIFEST", help="this audit's sweep manifest path"
    )
    p.add_argument(
        "--wait",
        type=float,
        help=f"seconds to wait for --recording (default {WAIT_SECONDS} with --sweep, else 0)",
    )
    p.add_argument(
        "--contexts", metavar="DATA", help="coverage data --record's suite writes"
    )
    p.add_argument("--why", help="--record with no command: why there is no recording")
    p.add_argument("--tools", metavar="JSON", help="the tool spec for --time")
    p.add_argument("--runs", type=_positive_int, default=RUNS)
    p.add_argument("--repo-name", help="override the name read from the origin remote")
    p.add_argument("command", nargs=argparse.REMAINDER, help="-- the suite command")
    return p


def _refuse_above_limit(load):
    try:
        check_load(load)
    except LoadTooHigh as exc:
        print(f"performance: refused: {exc}", file=sys.stderr)
        sys.exit(3)


def _print(rows):
    for row in rows:
        print(json.dumps(row))


def time_main(args):
    load = os.getloadavg()[0]
    _refuse_above_limit(load)
    root = os.path.realpath(args.time)
    repo = args.repo_name or repo_name(root)
    try:
        rows = []
        if args.tools:
            with Path(args.tools).open(encoding="utf-8") as f:
                tools = json.load(f)
            rows += tool_rows(
                tools,
                args.runs,
                time.perf_counter,
                lambda cmd: (
                    subprocess.run(
                        shlex.split(cmd), cwd=root, capture_output=True
                    ).returncode
                ),
                load,
            )
        rows += runtime_rows(root, repo, run_timing_script_in(root), load)
        if not rows:
            raise DurationsFailed(
                f"nothing measured: no --tools, and {repo} is not a shipping repo"
            )
    except (DurationsFailed, OSError, ValueError) as exc:
        print(f"performance: {exc}", file=sys.stderr)
        sys.exit(2)
    _print(rows)


def run_main(args, p):
    root = os.path.realpath(args.run)
    now, load = time.time(), os.getloadavg()[0]
    sweep = sweep_id(args.sweep) if args.sweep else None
    try:
        if args.durations:
            with Path(args.durations).open(encoding="utf-8") as f:
                rows = run_audit(root, json.load(f), now, load)
        elif args.recording:
            wait = args.wait if args.wait is not None else WAIT_SECONDS if sweep else 0
            rows = read_recording(args.recording, root, sweep, wait, now, load)
        elif args.no_recording:
            rows = [lens_not_run("test cost", args.no_recording)]
        else:
            p.error("--run needs --durations, --recording or --no-recording")
        rows += pattern_rows(root)
    except LoadTooHigh as exc:
        print(f"performance: refused: {exc}", file=sys.stderr)
        sys.exit(3)
    except (DurationsFailed, OSError, ValueError, RuntimeError) as exc:
        print(f"performance: {exc}", file=sys.stderr)
        sys.exit(2)
    if not any(r["category"] == "slow-test" for r in rows) and not any(
        r["category"] == "lens-not-run" and r["extra"]["lens"] == "test cost"
        for r in rows
    ):
        print("performance: test cost: measured, none over the floor", file=sys.stderr)
    _print(rows)


def main(argv):
    p = _parser()
    args = p.parse_args(argv[1:])
    if args.command[:1] == ["--"]:
        args.command = args.command[1:]
    if args.check_load:
        load = os.getloadavg()[0]
        print(f"load_1min={load:.2f} max={MAX_LOAD:g}")
        _refuse_above_limit(load)
    elif args.time:
        time_main(args)
    elif args.run:
        run_main(args, p)
    else:
        if not args.command and not (args.why and args.sweep):
            p.error("--record needs `-- <suite command>`, or --sweep and --why")
        sweep = sweep_id(args.sweep) if args.sweep else None
        sys.exit(record(args.record, args.command, sweep, args.contexts, args.why))


if __name__ == "__main__":
    main(sys.argv)
