#!/usr/bin/env python3
"""Review ledger: one JSONL row per review run, and a per-review-type value table.

    review_ledger.py harvest [--cache DIR] [--transcripts DIR] [--ledger PATH] [--review-file PATH]
    review_ledger.py append  --repo R --ticket N --type standards|spec|correctness|verification
                             [--round K] [--cache DIR] [--transcripts DIR] [--ledger PATH]
    review_ledger.py append  --repo R --ticket N --type witness-mutation|call-site-mutation|worker-mutation
                             --mutation-id ID --seconds S --status-file PATH
                             [--mutated-file F --old-sha256 H] [--output-file PATH] [--tokens I,O,CW,CR]
                             [--round K] [--ledger PATH]
    review_ledger.py append  --repo R --ticket N --type standards|spec|correctness --skip-reason WHY [--ledger PATH]
    review_ledger.py correct --repo R --ticket N --row ROW_ID --outcome red|green|unknown --reason WHY
                             [--ledger PATH]
    review_ledger.py disposition --repo R --ticket N --row ROW_ID --disposition strengthened|rewrote|accepted
                             --reason WHY [--sha FIX_SHA] [--ledger PATH]
    review_ledger.py escapes --repo-dir CHECKOUT [--ledger PATH] [--days 14] [--fix-pattern RE] [--no-fetch]
                             [--format md|json]
    review_ledger.py cache-dir [--repo NAME]
    review_ledger.py report  [--ledger PATH] [--weights FILE] [--prices FILE] [--split 1/k|none]
                             [--format md|json]

Rules every command holds:
- A cost, outcome or sidecar that cannot be read is `unknown` with the reason, never zero or clean.
- A harvest replaces earlier harvest rows and never deletes a row `append` wrote (`merge_harvest`).
- A wrong mutation row is corrected by an appended `correction` row, never edited. `read_ledger` is
  every reader's door and serves the corrected outcome; `update_ledger` alone reads the file raw.
- Weights, the overlap split and prices live in `report`, never the ledger: changing them needs no reharvest.
- `gemini-gate` and `gemini-audit` rows are retired: nothing writes them, every reader still reads them.
- An unknown row type stops every reader and writer: a skipped row would read as a review that never ran.
- A verification pass never counts toward overlap.
- Mutation rows come only from `append`, one per mutation id, with no findings and no tokens; a status
  file word other than `red`, `green` or `unknown` reads `unknown`.
- A wall clock over one day is a timestamp written as a duration: `append` refuses it, readers serve `unknown`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_append import (
    _APPEND_ARGS,
    APPEND_CHOICES,
    append_family,
    cmd_append,
    cmd_correct,
    cmd_disposition,
)
from ledger_escapes import ESCAPE_DAYS, FIX_PATTERN, cmd_escapes
from ledger_merge import cmd_harvest
from ledger_outcomes import findings_name
from ledger_report import cmd_report
from ledger_schema import (
    DEFAULT_LEDGER,
    DEFAULT_TRANSCRIPTS,
    DISPOSITIONS,
    MUTATION_OUTCOMES,
    sidecar_digest,
)
from ledger_store import read_ledger, update_ledger
from review_cache import REVIEWS_ROOT, CacheDirError, cache_dir_for, fold_repo

# Re-exported for `implement/fix_check_findings.py`, and `update_ledger` for the ledger-rewrite rule in
# `flow/claude/settings.json`.
__all__ = [
    "DEFAULT_LEDGER",
    "findings_name",
    "main",
    "parse_append",
    "read_ledger",
    "sidecar_digest",
    "update_ledger",
]


def cmd_cache_dir(args) -> int:
    try:
        print(
            REVIEWS_ROOT / fold_repo(args.repo)
            if args.repo
            else cache_dir_for(Path.cwd())
        )
    except CacheDirError as e:
        print(f"review_ledger cache-dir: {e}", file=sys.stderr)
        return 2
    return 0


def parse_append(argv: list[str]) -> argparse.Namespace:
    """`append`'s arguments, parsed by the parser of the one type `--type` names; a flag
    of another family is refused."""
    pre = argparse.ArgumentParser(prog="review_ledger.py append", add_help=False)
    pre.add_argument("--type", choices=APPEND_CHOICES, required=True)
    row_type = pre.parse_known_args(argv)[0].type
    family = append_family(row_type)
    p = argparse.ArgumentParser(prog=f"review_ledger.py append --type {row_type}")
    p.add_argument(
        "--repo", required=True, help="the review cache's repo directory name"
    )
    p.add_argument("--type", choices=APPEND_CHOICES, required=True)
    p.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    for flag, (kwargs, families) in _APPEND_ARGS.items():
        if family in families:
            p.add_argument(flag, **kwargs)
    absent = {flag.lstrip("-").replace("-", "_"): None for flag in _APPEND_ARGS}
    return p.parse_args(argv, namespace=argparse.Namespace(**{**absent, "round": 1}))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else [str(a) for a in argv]
    if argv[:1] == ["append"]:
        return cmd_append(parse_append(argv[1:]))
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("harvest")
    h.add_argument("--cache", type=Path, default=REVIEWS_ROOT)
    h.add_argument("--transcripts", type=Path, help=f"default {DEFAULT_TRANSCRIPTS}")
    h.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    h.add_argument("--review-file", type=Path)
    h.set_defaults(func=cmd_harvest)
    c = sub.add_parser(
        "cache-dir",
        help="print this repo's review cache directory, folded by fold_repo (#1527)",
    )
    c.add_argument(
        "--repo",
        help="a repo name to fold, for a caller with no checkout; default: the repo of the "
        "current directory",
    )
    c.set_defaults(func=cmd_cache_dir)
    # Read by `parse_append`, never here: listed so the usage names it.
    sub.add_parser(
        "append", help="`append --type T --help` lists the flags type T takes"
    )
    e = sub.add_parser(
        "escapes",
        help="bugs fixed on the default branch within days of a reviewed PR landing, "
        "on lines it wrote, by skipped review component (#1401)",
    )
    e.add_argument(
        "--repo-dir", type=Path, required=True, help="a checkout of the reviewed repo"
    )
    e.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    e.add_argument("--days", type=int, default=ESCAPE_DAYS)
    e.add_argument(
        "--fix-pattern",
        default=FIX_PATTERN,
        help="regex a fix commit's subject must match",
    )
    e.add_argument(
        "--no-fetch",
        action="store_true",
        help="read origin as it stands, without `git fetch origin`",
    )
    e.add_argument("--format", choices=("md", "json"), default="md")
    e.set_defaults(func=cmd_escapes)
    k = sub.add_parser(
        "correct",
        help="append a row superseding one mutation row's outcome; nothing is rewritten (#1658)",
    )
    k.add_argument("--repo", required=True)
    k.add_argument("--ticket", type=int, required=True)
    k.add_argument(
        "--row", required=True, help="the row_id of the mutation row that is wrong"
    )
    k.add_argument(
        "--outcome",
        choices=MUTATION_OUTCOMES,
        required=True,
        help="what it should read",
    )
    k.add_argument("--reason", required=True, help="why the row was wrong")
    k.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    k.set_defaults(func=cmd_correct)
    d = sub.add_parser(
        "disposition",
        help="record what the worker did with one green of its own mutation (#2114)",
    )
    d.add_argument("--repo", required=True)
    d.add_argument("--ticket", type=int, required=True)
    d.add_argument(
        "--row", required=True, help="the row_id of the worker-mutation green"
    )
    d.add_argument("--disposition", choices=DISPOSITIONS, required=True)
    d.add_argument("--reason", required=True)
    d.add_argument(
        "--sha", help="the commit that fixed the test (strengthened, rewrote)"
    )
    d.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    d.set_defaults(func=cmd_disposition)
    r = sub.add_parser("report")
    r.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    r.add_argument("--weights", type=Path)
    r.add_argument(
        "--prices",
        type=Path,
        help="JSON: model -> {input, output, cache_write, cache_read} "
        "dollars per million tokens",
    )
    r.add_argument("--split", choices=("1/k", "none"), default="1/k")
    r.add_argument("--format", choices=("md", "json"), default="md")
    r.set_defaults(func=cmd_report)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
