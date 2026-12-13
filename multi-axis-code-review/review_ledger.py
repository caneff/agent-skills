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
    review_ledger.py migrate [--ledger PATH]
    review_ledger.py report  [--ledger PATH] [--weights FILE] [--prices FILE] [--split 1/k|none]
                             [--format md|json]

`harvest` reads the findings and dispositions sidecars under a review cache
(the layout `tally_review_axes.py` reads) and writes one row per axis run for
standards, spec, correctness and verification, plus an over-engineering row
holding the standards report's `OE` findings. It joins each finding's outcome
from `dispositions-<n>.jsonl` and its severity from the findings sidecar by id,
normalises drifted outcome labels, and marks each finding unique or shared
across the reviewers on the same ticket. Every label mapping, unmapped value,
overlap match and unjoinable disposition goes to the review file. Rows are
keyed by row id, so harvesting the same tree twice rewrites the same rows; a
harvest replaces every earlier harvest row, and never deletes a row `append` wrote
or loses what it knew (`merge_harvest`, #1304).
A sidecar whose name is off the harvested patterns, an unreadable line and an
empty sidecar are listed or marked `unknown`, never dropped or read as clean.

Cost (#1266) is read from the diff-reviewer subagent transcripts under
`--transcripts` (`<project>/<session>/subagents/agent-<id>.{jsonl,meta.json}`): the
project directory names the repo and the worktree's ticket, the description and first
message name the axis and round. Tokens by kind come from each message's `usage`
(a streamed message counts once), wall clock from the first and last timestamps. A row
with no attributable transcript, or a transcript with no `usage`, is `unknown` with the
reason, never zero; over-engineering's cost stays inside its standards row. A transcript
no row holds becomes a row with unknown findings; one that cannot be attributed is listed.
A mutation row written with a wrong outcome is corrected, never edited (#1658): `correct`
appends a `correction` row naming it by id, and `read_ledger` (every reader's door: `report`,
`escapes`, `fix_check`, the audit range) serves the named row with the correction's outcome,
the highest-numbered correction of a row winning. The false row's line stays in the file;
`update_ledger` alone reads it raw. A correction holds the digest of the row it was made
against, so a mutation re-run under the same id is not read as already corrected.
A verification pass never counts toward overlap. Severity weights, the overlap split and
the price table (`--prices`, dollars per million tokens by model) live in `report`, never
in the ledger, so changing any of them needs no reharvest. `report` sums cost over known
rows only, counts the rest, and divides value by dollars over rows whose cost and findings
are both known.

Gemini rows are harvested from `gemini-adversarial-<n>-gate.{json,out}` records in the cache and typed
`gemini-gate` (a record of any other phase is listed, not harvested), wall clock from the
record's `started` and `completed`, findings from the `.out`'s `- [severity] title (file:lines)` lines with
severity as written, outcomes from the ticket's dispositions sidecar lines `gemini-gate-<label>` (label: the
finding's number, or its severity's initial and number among that severity; a split disposition's two halves
`<id>a` and `<id>b` join as one; no such line is `unknown`). A record with a non-zero status is a refusal
row: no findings, counted in `report`'s `refused` column and never in `clean passes`. A `.out` whose
findings cannot be read is `unknown`, never empty.

The Gemini pass and its weekly audit were retired (#2582): no `append` writes a `gemini-gate` or
`gemini-audit` row now, and every reader still reads the rows already written. Those rows hold what
the record of each run held: `session_tokens` (the session's totals, `unknown` where `agy` gave
no figure), and a usage change computed from `usage_before` and `usage_after`, each `<percent>
<resetsAt>` as `implement/gemini-usage-gate.py --percent` prints it, taken just before the launch
and just after the run. The change is the percentage points between the two readings of one
window (the reset time names the window). A reading that is missing, unreadable or failed, two
readings of different windows, and a percentage that fell are `unknown` with the reason, never
zero; `harvest` reads a pass record's readings the same way. A pass not launched was written with
`--skip-reason` and no record: zero wall clock and a known zero change, findings status `skipped`,
counted in `report`'s `skipped` column and never in `clean passes`. A run refused as raced or stale
carries `refusal`: the row holds no findings and counts as refused, and a later `harvest` keeps it.
An audit row covers the merged PRs that skipped the pass, no ticket: `prs`, `range`, findings
whose outcomes are `unknown`; `report` gives it its own row and counts its PRs under `audited PRs`.

A row type the ledger does not know stops every reader and writer with a non-zero exit naming it: a
skipped row would read as a review that never ran. `migrate` is the one-time move of the retired pass's
rows (every ARCHIVED_PREFIX type) into an archive beside the ledger, each line byte for byte;
a second run moves nothing and writes nothing.

Mutation rows (#1270) come only from `append`, one per mutation id: the outcome (`red`, `green`
or `unknown`) and the mutation's wall clock, no findings and no tokens (a reviewer's tokens stay
with its correctness row). A status file holds one of the words `red`, `green`, `unknown` (the witness
recipe writes them and owns the exit-status mapping); anything else is `unknown`, never red or green. `report` gives a mutation type its red rate
over the mutations whose outcome is known, and counts the `unknown` ones beside it.

A wall clock over one day (86,400s) is a timestamp written as a duration (#2113): `append --seconds`
refuses it, and `read_ledger` serves an already-written one as `unknown` with the reason, never summed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_append import append_family, cmd_append, cmd_correct, cmd_disposition
from ledger_escapes import ESCAPE_DAYS, FIX_PATTERN, cmd_escapes
from ledger_gemini import parse_gemini_out
from ledger_merge import cmd_harvest
from ledger_outcomes import findings_name
from ledger_report import cmd_report
from ledger_schema import (
    APPEND_TYPES,
    ARCHIVED_NAME,
    DEFAULT_LEDGER,
    DEFAULT_TRANSCRIPTS,
    DISPOSITIONS,
    MUTATION_OUTCOMES,
    MUTATION_TYPES,
    TOKEN_KINDS,
    sidecar_digest,
)
from ledger_store import cmd_migrate, read_ledger, update_ledger
from review_cache import REVIEWS_ROOT, CacheDirError, cache_dir_for, fold_repo

# Re-exported for `implement/fix_check.py`, and `update_ledger` for the ledger-rewrite rule in
# `flow/claude/settings.json`.
__all__ = [
    "DEFAULT_LEDGER",
    "findings_name",
    "main",
    "parse_append",
    "parse_gemini_out",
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


# Each `append` flag, and the families that take it beside --repo, --type and --ledger. A type's
# parser holds only its family's flags, so argparse refuses any other by name.
_APPEND_ARGS = {
    "--ticket": (
        {"type": int, "required": True},
        ("axis", "verification", "mutation"),
    ),
    "--round": ({"type": int, "default": 1}, ("axis", "verification", "mutation")),
    "--cache": (
        {"type": Path, "help": f"default {REVIEWS_ROOT}"},
        ("axis", "verification"),
    ),
    "--transcripts": (
        {"type": Path, "help": f"default {DEFAULT_TRANSCRIPTS}"},
        ("axis", "verification"),
    ),
    "--mutation-id": ({"help": "the id the mutation is reported by"}, ("mutation",)),
    "--status-file": (
        {"type": Path, "help": "the witness check's status file for the id"},
        ("mutation",),
    ),
    "--seconds": ({"type": float, "help": "the mutation's wall clock"}, ("mutation",)),
    "--mutated-file": ({"help": "the file the mutation changed"}, ("mutation",)),
    "--old-sha256": (
        {
            "help": "sha256 of the --old text, so a reviewer's green at the same target joins"
        },
        ("mutation",),
    ),
    "--output-file": (
        {
            "type": Path,
            "help": "the covering command's captured output; a red's failing test is read from it",
        },
        ("mutation",),
    ),
    "--tokens": (
        {"help": f"a worker's mutation-pass tokens: {','.join(TOKEN_KINDS)}"},
        ("mutation",),
    ),
    "--skip-reason": (
        {"help": "the run was not launched, and why; nothing is read"},
        ("axis",),
    ),
}


# `gemini-gate` and `gemini-audit` rows are still read; #2582 retired the pass, so none is appended.
APPEND_CHOICES = APPEND_TYPES + MUTATION_TYPES


def parse_append(argv: list[str]) -> argparse.Namespace:
    """`append`'s arguments, read by the parser of the one type `--type` names. A flag of
    another family is refused by argparse; an absent one reads as None (`--round` as 1)."""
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
    m = sub.add_parser(
        "migrate",
        help=f"move the retired {ARCHIVED_NAME} rows into an archive beside the ledger (#2244)",
    )
    m.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    m.set_defaults(func=cmd_migrate)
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
