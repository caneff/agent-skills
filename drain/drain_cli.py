"""`drain.py`'s command line. A run takes `--once`, `--max`, `--anchor`, `--bundle-max` and
`--backend`; `--stop --reason "<why>"` and `--resume` work a hold instead (`drain_hold.py`),
on `--repo`'s checkout or, with `--all`, on every repo. The contract: `drain/CONTRACT.md`.
"""

import argparse

import drain_config


def positive(text):
    if int(text) < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return int(text)


def parse(argv):
    """The parsed arguments; a malformed line exits 2."""
    parser = argparse.ArgumentParser(
        description="work the ready-for-agent queue, one bundle at a time"
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--repo", help="the repo's primary checkout (default: here)")
    where.add_argument(
        "--all", action="store_true", help="with --stop or --resume: every repo"
    )
    hold = parser.add_mutually_exclusive_group()
    hold.add_argument(
        "--stop",
        action="store_true",
        help="hold the repo, then SIGTERM its live drain; needs --reason",
    )
    hold.add_argument(
        "--resume", action="store_true", help="lift the hold; starts nothing"
    )
    parser.add_argument("--reason", help="why, for --stop")
    parser.add_argument("--once", action="store_true", help="one bundle, then stop")
    parser.add_argument(
        "--max", type=positive, default=None, help="stop after this many tickets"
    )
    parser.add_argument("--bundle-max", type=positive, default=None)
    parser.add_argument(
        "--anchor",
        type=positive,
        default=None,
        help="start the first bundle from this ticket, not the oldest ready one",
    )
    parser.add_argument(
        "--backend", choices=drain_config.BACKENDS, default=None, help="claude or agy"
    )
    args = parser.parse_args(argv)
    if args.all and not (args.stop or args.resume):
        parser.error("--all goes with --stop or --resume")
    if args.stop and not (args.reason or "").strip():
        parser.error('--stop needs --reason "<why>"')
    if args.reason is not None and not args.stop:
        parser.error("--reason goes with --stop")
    run_flags = (args.once, args.max, args.anchor, args.bundle_max, args.backend)
    if (args.stop or args.resume) and any(run_flags):
        parser.error("--stop and --resume take no flag of a run")
    args.bundle_max = args.bundle_max or drain_config.BUNDLE_MAX
    args.repo = args.repo or "."
    return args
