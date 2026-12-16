#!/usr/bin/env python3
"""The audit sweep driver.

Runs each guarded audit as its own `claude -p "/name"` process, or on the
`agy` backend as its own `agy -p "/name"` process (several audit
skills carry `disable-model-invocation`, so only an explicit `-p "/name"`
slash invocation gets past the guard — a subagent fan-out would silently
lose them), collects the report folders under one `collection/` dir, and
builds `index.html`.

A sweep is three steps: plan (ask the staleness cache what still needs a run),
execute (the only step that spawns audits), collect (assemble the collection
and render the index). The `index` mode calls collect alone.

`--backend claude|agy` picks what runs every audit, the synthesis and the
mutation prepass. With none, it follows the caller: Claude from a Claude Code
session (`CLAUDECODE=1`), `agy` from an `agy` session or a bare terminal. On
`agy` no `claude` process starts, `SWEEP_AGY_TIMEOUT` is each run's timeout and
`SWEEP_JOBS` still sizes the pool.

Environment: `SWEEP_JOBS` caps how many audits a sweep runs at once after
the smoke test (a positive integer, default 4; anything else exits 2 before
any audit starts). `MUTATION_JOBS` does the same for the modules of a
`mutation` sweep (default 4); `MUTATION_CONCURRENCY` bounds the workers each
of those modules' Stryker or mutmut starts (default 2, read by
`mutation-audit/audit.py`).
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "harness"))
from multi import load_mode, multi_mode
from multi_index import multi_index_mode
from mutation import mutation_mode
from procs import AGY, BACKENDS, caller_backend

# `scheduled.py` reads these as `driver.<name>`.
from records import cache_base, repo_key  # noqa: F401
from suggest import DEFAULT_ROOTS, suggest_mode
from sweep import (
    RUN_TTL_DAYS,  # noqa: F401
    rebuild_index,
    sweep,
)
from sweep_record import Outcome, _sweep_origin_default  # noqa: F401


def _split(value):
    """A comma-separated flag value as a list — the one place the CLI splits."""
    return [v.strip() for v in value.split(",") if v.strip()]


def _modules(value):
    """`--modules`: a list naming at least one module. An empty one is refused,
    never read as a run that mutated nothing."""
    modules = _split(value)
    if not modules:
        raise argparse.ArgumentTypeError(f"{value!r} names no module")
    return modules


def _backend_flag(p):
    p.add_argument(
        "--backend",
        choices=BACKENDS,
        help="what runs the audits (default: claude from a Claude Code session, else agy)",
    )


def _backend(args):
    """The backend as the mode's keyword, left out for Claude, the modes'
    default."""
    name = args.backend or caller_backend(os.environ)
    return {"backend": name} if name == AGY else {}


def _sweep_flags(p):
    """The flags a sweep takes, shared by `sweep` and `multi`."""
    p.add_argument(
        "--out", metavar="DIR", help="write into DIR, accumulating (no wipe)"
    )
    p.add_argument("--only", metavar="A,B", type=_split, help="run just these audits")
    p.add_argument(
        "--short",
        action="store_true",
        help="run only the short set (see audits_data.py)",
    )
    p.add_argument(
        "--second-opinion",
        action="store_true",
        help="also run every audit on agy and show both reports (spends agy quota; never fails the sweep)",
    )
    _backend_flag(p)


def _parser():
    p = argparse.ArgumentParser(
        prog="driver.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    modes = p.add_subparsers(dest="mode", metavar="MODE", required=True)

    m = modes.add_parser(
        "sweep",
        help="sweep one repo",
        description="Sweep one repo: plan, execute, collect.",
    )
    m.add_argument(
        "repo",
        nargs="?",
        default=str(Path.cwd()),
        help="repo to audit (default: the current directory)",
    )
    _sweep_flags(m)
    m.add_argument(
        "--force",
        action="store_true",
        help="bypass the staleness cache, run everything",
    )
    m.set_defaults(
        run=lambda a: sweep(
            a.repo,
            a.out,
            a.only,
            a.short,
            a.force,
            a.second_opinion,
            **_backend(a),
        )
    )

    m = modes.add_parser(
        "index",
        help="rebuild the index over a finished collection",
        description="Rebuild the index only, over --out DIR's reports; runs no audit, "
        "only the synthesis pass.",
    )
    m.add_argument(
        "repo",
        nargs="?",
        default=str(Path.cwd()),
        help="the repo the reports are of (default: the current directory)",
    )
    m.add_argument(
        "--out", metavar="DIR", required=True, help="the dir whose reports to index"
    )
    _backend_flag(m)
    m.set_defaults(run=lambda a: rebuild_index(a.repo, a.out, **_backend(a)))

    m = modes.add_parser(
        "multi",
        help="sweep each owned repo from a fresh worktree of its default branch",
        description="Sweep each owned repo in turn from a fresh worktree of its default branch "
        "(`origin/HEAD`), "
        "storing each sweep under ~/.local/share/all-audits/ (#1679), and the "
        "multi-repo index linking them under ~/.local/share/all-audits/multi/<sweep-id>/ "
        "(#1721; SKILL.md § Multi-repo).",
    )
    m.add_argument("repos", nargs="+", metavar="REPO", help="the repos to sweep")
    _sweep_flags(m)
    m.add_argument(
        "--force",
        action="store_true",
        help="bypass the staleness cache, run everything, and sweep a repo whose earlier audit record "
        "is still open (the new record links the open one) (#1681)",
    )
    m.set_defaults(
        run=lambda a: multi_mode(
            a.repos,
            a.out,
            a.only,
            a.short,
            a.force,
            a.second_opinion,
            **_backend(a),
        )
    )

    m = modes.add_parser(
        "multi-index",
        help="rebuild a multi pass's page",
        description="Rebuild a multi pass's page from its recorded state (or, for a pass that "
        "recorded none, from the stored sweeps carrying SWEEP_ID) and print its "
        "index; runs no claude (#1721).",
    )
    m.add_argument(
        "sweep_id", metavar="SWEEP_ID", help="the pass's sweep id, YYYYMMDD-HHMMSS"
    )
    m.set_defaults(run=lambda a: multi_index_mode(a.sweep_id))

    m = modes.add_parser(
        "load",
        help="rebuild a stored sweep for triage",
        description="Rebuild the stored sweep of audit record ISSUE and print its index, for "
        "/all-audits triage; runs no claude (#1684).",
    )
    m.add_argument(
        "issue", type=int, metavar="ISSUE", help="the audit record's issue number"
    )
    m.add_argument(
        "repo_name",
        nargs="?",
        metavar="REPO",
        help="the repo name, to pick between repos sharing the number",
    )
    m.set_defaults(run=lambda a: load_mode(a.issue, a.repo_name))

    m = modes.add_parser(
        "suggest",
        help="print the owned repos worth sweeping",
        description="Print the owned repos with a PR in the last 14 days and a local checkout, "
        "one path each, for multi (#1683).",
    )
    m.add_argument(
        "--roots",
        metavar="DIR,DIR",
        type=_split,
        default=_split(DEFAULT_ROOTS),
        help="the directories holding local checkouts (default ~/src,~/.agents)",
    )
    m.set_defaults(run=lambda a: suggest_mode(a.roots))

    m = modes.add_parser(
        "mutation",
        help="mutation-audit modules, one fresh git worktree each",
        description="Run mutation-audit on each module, one fresh git worktree at a time. With "
        "neither --modules nor --all, a prepass picks the modules.",
    )
    m.add_argument(
        "repo",
        nargs="?",
        default=str(Path.cwd()),
        help="repo to audit (default: the current directory)",
    )
    m.add_argument(
        "--out", metavar="DIR", help="write into DIR, accumulating (no wipe)"
    )
    which = m.add_mutually_exclusive_group()
    which.add_argument(
        "--modules", metavar="A.PY,B.PY", type=_modules, help="the modules to mutate"
    )
    which.add_argument(
        "--all",
        action="store_true",
        help="every module the suggest list names, no MUTATION_MAX cap "
        "(prints the module count and a cost estimate first)",
    )
    _backend_flag(m)
    m.set_defaults(
        run=lambda a: mutation_mode(
            a.repo, a.modules, a.out, whole_repo=a.all, **_backend(a)
        )
    )
    return p


def main(argv):
    parser = _parser()
    args = parser.parse_args(argv[1:])
    if getattr(args, "second_opinion", False) and _backend(args):
        parser.error(
            "--second-opinion adds agy beside Claude; on the agy backend there is "
            "no second one (pass --backend claude)"
        )
    args.run(args)


if __name__ == "__main__":
    main(sys.argv)
