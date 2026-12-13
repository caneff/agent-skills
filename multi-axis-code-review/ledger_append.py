"""Every `append`, `correct` and `disposition` command."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_fields import (
    _MUTATION_ID_RE,
    _NO_DISPOSITION,
    _failing_test_field,
    _finite_nonneg,
    _tokens_arg,
    _unknown_cost_why,
    _unknown_field,
    read_status,
)
from ledger_harvest import harvest_cache
from ledger_merge import _keep_known, rescore
from ledger_schema import (
    APPEND_TYPES,
    CORRECTION_TYPE,
    DEFAULT_TRANSCRIPTS,
    DISPOSITION_TYPE,
    MUTATION_TYPES,
    REVIEWER_TYPES,
    SKIPPABLE_AXES,
    TOKEN_KINDS,
    new_row,
    not_launched_cost,
    sidecar_digest,
)
from ledger_store import (
    MAX_WALL_SECONDS,
    check_correctable,
    fold_corrections,
    row_digest,
    update_ledger,
)
from review_cache import REVIEWS_ROOT, fold_repo


def cmd_append_mutation(args) -> int:
    """Write the one row of a mutation that just ran. Its outcome comes from a status file and
    nothing else (#1969: no hand-written outcome), its wall clock from `--seconds`; there is no
    cache or transcript to read."""
    try:
        if not args.mutation_id or not _MUTATION_ID_RE.fullmatch(args.mutation_id):
            raise ValueError(
                "a mutation row needs --mutation-id made of letters, digits, . - _"
            )
        if args.status_file is None:
            raise ValueError(
                "a mutation row needs --status-file, the witness check's status file for the id"
            )
        seconds = _finite_nonneg(args.seconds)
        if seconds is None:
            raise ValueError(
                "a mutation row needs --seconds, its wall clock as a finite number of seconds"
            )
        if seconds > MAX_WALL_SECONDS:
            raise ValueError(
                f"--seconds {args.seconds} is over the {MAX_WALL_SECONDS}s (one day) bound: "
                "it looks like a timestamp, not a duration; pass the run's elapsed seconds"
            )
        outcome, timed_out = read_status(args.status_file.read_text())
        if (args.mutated_file is None) != (args.old_sha256 is None):
            raise ValueError("--mutated-file and --old-sha256 go together")
        if args.old_sha256 is not None and not re.fullmatch(
            r"[0-9a-f]{64}", args.old_sha256
        ):
            raise ValueError(
                "--old-sha256 is the 64 hex digits of the --old text's sha256"
            )
        output = (
            args.output_file.read_text(errors="replace")
            if args.output_file is not None
            else None
        )
        if args.tokens is not None and args.type != "worker-mutation":
            raise ValueError("--tokens is for worker-mutation rows only")
        tokens = _tokens_arg(args.tokens, args.type)
    except (OSError, ValueError) as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    seconds = int(seconds) if seconds == int(seconds) else seconds
    repo = fold_repo(args.repo)
    row_id = f"{repo}/{args.ticket}/{args.type}/{args.round}/{args.mutation_id}"
    row = new_row(
        row_id,
        repo,
        [args.ticket],
        args.type,
        args.round,
        args.mutation_id,
        [],
        {"status": "not-applicable", "reason": "a mutation row holds no findings"},
        [],
        cost={
            "tokens": tokens,
            "wall_clock": {"status": "known", "seconds": seconds},
        },
        origin="append",
        own_keys={
            "mutation_id": args.mutation_id,
            "outcome": outcome,
            "target": (
                {
                    "status": "known",
                    "file": args.mutated_file,
                    "old_sha256": args.old_sha256,
                }
                if args.mutated_file is not None
                else _unknown_field(
                    "the mutation was given as a patch, or no target was passed"
                )
            ),
            "failing_test": _failing_test_field(outcome, output, timed_out),
            "disposition": (
                _unknown_field(_NO_DISPOSITION)
                if args.type == "worker-mutation" and outcome == "green"
                else {
                    "status": "not-applicable",
                    "reason": "only a worker's green is disposed",
                }
            ),
            **({"timeout": True} if timed_out else {}),
        },
    )
    try:
        update_ledger(args.ledger, lambda ledger: ledger.update({row_id: row}))
    except ValueError as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    print(f"appended 1 row to {args.ledger}: {row_id} ({outcome})")
    return 0


def cmd_append_axis_skip(args) -> int:
    """Write the row of a review axis that was switched off for this PR (the ablation), so the
    escape measure can attribute a later bug to the missing review. It reads no cache and costs
    nothing: the run never started."""
    if not args.skip_reason.strip() or args.cache is not None or args.round != 1:
        print(
            "review_ledger append: --skip-reason is a non-empty reason, alone, round 1: an axis not run "
            "has no sidecar to read",
            file=sys.stderr,
        )
        return 2
    repo = fold_repo(args.repo)
    stem = f"axis-skipped-{args.ticket}-{args.type}"
    row = new_row(
        f"{repo}/{args.ticket}/{args.type}/1/{stem}",
        repo,
        [args.ticket],
        args.type,
        1,
        stem,
        [],
        {"status": "skipped", "reason": args.skip_reason},
        [],
        cost=not_launched_cost("review"),
        own_keys={"skip_reason": args.skip_reason},
    )
    return _write_appended(args, [row])


def _write_appended(args, mine: list[dict], refresh: list[dict] = ()) -> int:
    """Write `mine` whole. Each `refresh` row is a rebuild of the ledger row it shares a row id
    with, merged into it by `_keep_known` as a harvest would, and only into a row `append`
    wrote: the axis rows a verification pass finds already appended, whose outcomes were
    `unknown` until its dispositions existed."""
    ticket = (mine[0]["repo"], mine[0]["ticket"])

    def add_rows(ledger: dict) -> None:
        ledger.update({r["row_id"]: {**r, "origin": "append"} for r in mine})
        for r in refresh:
            old = ledger.get(r["row_id"])
            if old and old.get("origin") == "append":
                ledger[r["row_id"]] = _keep_known(old, r)
        # The ticket's other reviewers may have appended already: re-split credit across all of them.
        rescore(ledger, ticket)

    try:
        update_ledger(args.ledger, add_rows)
    except ValueError as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    print(
        f"appended {len(mine)} row(s) to {args.ledger}: {', '.join(r['row_id'] for r in mine)}"
    )
    return 0


def _harvest_for_append(args) -> list[dict]:
    """The rows a harvest writes for `args.repo` #`args.ticket`; FileNotFoundError when the
    transcripts tree is missing."""
    transcripts = args.transcripts or DEFAULT_TRANSCRIPTS
    if not transcripts.is_dir():
        raise FileNotFoundError(f"transcripts tree not found: {transcripts}")
    return harvest_cache(args.cache, transcripts, only=(args.repo, args.ticket))[0]


def _findings_source(row: dict) -> str | None:
    """The findings sidecar a row was harvested from, None when it has none."""
    return next(
        (x for x in row["status"]["sources"] if Path(x).name.startswith("findings-")),
        None,
    )


def _stamp_appended_rows(cache: Path, mine: list[dict]) -> str | None:
    """Refuse (return why) a row whose cost is unknown for a verification row; otherwise date each
    row to the sidecar it was appended for (#1555), so a later dispatch's gate can tell this wave's
    row from an earlier one's. None when every row is stamped."""
    for r in mine:
        if why := _unknown_cost_why(r):
            return f"{r['row_id']}: {why}"
        source = _findings_source(r)
        if source:
            try:
                r["sidecar_sha256"] = sidecar_digest(cache / source)
            except OSError as e:
                return f"{source} is unreadable: {e}"
    return None


def cmd_append(args) -> int:
    """Write the rows of one review that just ran: what `harvest` would write for that
    ticket's sidecars and transcripts, selected by type and round. A review's own cost or
    findings sidecar being absent is a refusal. An unattributable cost is a refusal for a
    verification row; for an axis row it is an `unknown` cost with its reason, never zero. An
    axis review ends before its dispositions exist, so its findings' outcomes are `unknown` until
    `harvest` joins them from the dispositions sidecar. (In a legacy run a verification pass's
    own `append --type verification` refilled them; the type is still accepted, for that
    history.)"""
    family = append_family(args.type)
    if family == "axis" and args.skip_reason is not None:
        return cmd_append_axis_skip(args)
    if family == "mutation":
        return cmd_append_mutation(args)
    args.cache = args.cache or REVIEWS_ROOT
    try:
        rows = _harvest_for_append(args)
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger append: {e}", file=sys.stderr)
        return 2
    want = {args.type} | ({"over-engineering"} if args.type == "standards" else set())
    mine = [r for r in rows if r["type"] in want and r["round"] == args.round]
    if not any(r["type"] == args.type and _findings_source(r) for r in mine):
        print(
            f"review_ledger append: no findings sidecar for {args.type} round {args.round} of "
            f"{args.repo} #{args.ticket} under {args.cache}",
            file=sys.stderr,
        )
        return 2
    if failed := _stamp_appended_rows(args.cache, mine):
        print(f"review_ledger append: {failed}", file=sys.stderr)
        return 2
    refresh = [
        r
        for r in rows
        if args.type == "verification"
        and r["round"] == args.round
        and r["type"] in REVIEWER_TYPES
        and r["type"] != "verification"
    ]
    return _write_appended(args, mine, refresh)


def cmd_correct(args) -> int:
    """Append a `correction` row that supersedes one mutation row's outcome. Nothing is rewritten
    or deleted: the false row stays, and `read_ledger` serves the correction in its place. The
    named row must exist, belong to `--repo` and `--ticket`, and be a mutation row."""
    if not args.reason.strip():
        print(
            "review_ledger correct: --reason must say why the row was wrong",
            file=sys.stderr,
        )
        return 2
    repo = fold_repo(args.repo)
    made: list[str] = []

    def add(ledger: dict) -> None:
        target = ledger.get(args.row)
        check_correctable(target, args.row)
        if target.get("repo") != repo or target.get("ticket") != args.ticket:
            raise ValueError(
                f"{args.row} belongs to {target.get('repo')} #{target.get('ticket')}, "
                f"not {repo} #{args.ticket}"
            )
        seq = 1 + max(
            (
                r.get("seq", 0)
                for r in ledger.values()
                if r.get("type") == CORRECTION_TYPE and r.get("corrects") == args.row
            ),
            default=0,
        )
        row_id = f"{args.row}/correction/{seq}"
        ledger[row_id] = {
            "row_id": row_id,
            "origin": "append",
            "type": CORRECTION_TYPE,
            "repo": repo,
            "ticket": args.ticket,
            "tickets": [args.ticket],
            "corrects": args.row,
            "seq": seq,
            "outcome": args.outcome,
            "reason": args.reason.strip(),
            "target_sha256": row_digest(target),
        }
        made.append(row_id)

    try:
        if not args.ledger.exists():
            raise ValueError(f"no ledger at {args.ledger}")
        update_ledger(args.ledger, add)
    except ValueError as e:
        print(f"review_ledger correct: {e}", file=sys.stderr)
        return 2
    print(f"appended 1 row to {args.ledger}: {made[0]} ({args.row} -> {args.outcome})")
    return 0


def cmd_disposition(args) -> int:
    """Append a `worker-disposition` row: what the worker did with one green of its own mutation
    (strengthened the test, rewrote it, or accepted the green) and why, with the fixing commit's
    sha for the first two. Nothing is rewritten; `read_ledger` serves it on the row. The row must
    be a worker-mutation row of `--repo` and `--ticket` whose outcome is green."""
    reason = args.reason.strip()
    if not reason:
        print("review_ledger disposition: --reason must say why", file=sys.stderr)
        return 2
    if args.disposition == "accepted" and (args.sha or "").strip():
        print(
            "review_ledger disposition: accepted fixed nothing, so it takes no --sha",
            file=sys.stderr,
        )
        return 2
    if args.disposition != "accepted" and not (args.sha or "").strip():
        print(
            f"review_ledger disposition: {args.disposition} needs --sha, the commit that fixed the test",
            file=sys.stderr,
        )
        return 2
    repo = fold_repo(args.repo)
    made: list[str] = []

    def add(ledger: dict) -> None:
        target = ledger.get(args.row)
        if target is None:
            raise ValueError(f"no row {args.row} in the ledger")
        # The outcome a reader sees, corrections applied, not the one first written.
        seen = next(
            (
                r
                for r in fold_corrections(list(ledger.values()))
                if r["row_id"] == args.row
            ),
            target,
        )
        if target.get("type") != "worker-mutation" or seen.get("outcome") != "green":
            raise ValueError(
                f"{args.row} is not a green worker-mutation row; only a worker's green is disposed"
            )
        if target.get("repo") != repo or target.get("ticket") != args.ticket:
            raise ValueError(
                f"{args.row} belongs to {target.get('repo')} #{target.get('ticket')}, "
                f"not {repo} #{args.ticket}"
            )
        seq = 1 + max(
            (
                r.get("seq", 0)
                for r in ledger.values()
                if r.get("type") == DISPOSITION_TYPE and r.get("disposes") == args.row
            ),
            default=0,
        )
        row_id = f"{args.row}/disposition/{seq}"
        ledger[row_id] = {
            "row_id": row_id,
            "origin": "append",
            "type": DISPOSITION_TYPE,
            "repo": repo,
            "ticket": args.ticket,
            "tickets": [args.ticket],
            "disposes": args.row,
            "seq": seq,
            "disposition": args.disposition,
            "reason": reason,
            "sha": (args.sha or "").strip() or None,
        }
        made.append(row_id)

    try:
        if not args.ledger.exists():
            raise ValueError(f"no ledger at {args.ledger}")
        update_ledger(args.ledger, add)
    except ValueError as e:
        print(f"review_ledger disposition: {e}", file=sys.stderr)
        return 2
    print(
        f"appended 1 row to {args.ledger}: {made[0]} ({args.row} -> {args.disposition})"
    )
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


def append_family(row_type: str) -> str:
    """Which `append` writer a type goes to, and so which flags it takes (`_APPEND_FLAGS`)."""
    if row_type in MUTATION_TYPES:
        return "mutation"
    return "axis" if row_type in SKIPPABLE_AXES else "verification"
