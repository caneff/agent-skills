from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_schema import (
    AUDIT_TYPE,
    AXIS_TYPES,
    MUTATION_TYPES,
    REVIEW_TYPES,
    TOKEN_KINDS,
    VALUE_OUTCOMES,
    _findings_state,
    is_gemini,
)
from ledger_store import read_ledger

DEFAULT_WEIGHTS = {"hard": 3, "judgement": 1, "high": 3, "medium": 2, "low": 1}


def _row_value(row: dict) -> tuple[float, int]:
    value, unweighted = 0.0, 0
    for f in row["findings"]:
        if f["outcome"] not in VALUE_OUTCOMES or f["overlap"] == "restated":
            continue
        weight = DEFAULT_WEIGHTS.get(f["severity"])
        if weight is None:
            unweighted += 1
            continue
        value += weight / f["k"]
    return value, unweighted


# The report's columns, in output order, with the value a family that does not carry the column
# reports. A family's builder returns only the columns that apply to it; `summarise` lays them over
# these defaults, so a column is absent from its builder, never computed and then nulled.
_TYPE_DEFAULTS = {
    "type": None,
    "rows": None,
    "findings": None,
    "value": None,
    "unique_share": None,
    "leftover_rate": None,
    "dispute_rate": None,
    "unknown_outcomes": None,
    "unweighted": None,
    "unknown_finding_rows": 0,
    "skipped_rows": None,
    "usage_percent": None,
    "unknown_usage_rows": None,
    "audited_prs": None,
    "refused_rows": 0,
    "clean_rows": None,
    "unknown_cost_rows": 0,
    "red_rate": None,
    "unknown_mutations": None,
    "cost_note": None,
    "tokens": None,
    "wall_clock_seconds": None,
}


def _review_columns(mine: list[dict], per_row: list) -> dict:
    findings = [f for r in mine for f in r["findings"]]
    value, unweighted = (
        sum(v for _, v, _ in per_row),
        sum(u for _, _, u in per_row),
    )
    known = [f for f in findings if f["outcome"] != "unknown"]
    rate = lambda outcome: (
        (sum(f["outcome"] == outcome for f in known) / len(known)) if known else None
    )
    return {
        "findings": len(findings),
        "value": round(value, 4),
        "unique_share": (
            sum(f["overlap"] == "unique" for f in findings) / len(findings)
        )
        if findings
        else None,
        "leftover_rate": rate("leftover"),
        "dispute_rate": rate("disputed"),
        "unknown_outcomes": len(findings) - len(known),
        "unweighted": unweighted,
    }


def _mutation_columns(mine: list[dict]) -> dict:
    outcomes = Counter(r.get("outcome") for r in mine)
    known_outcomes = outcomes["red"] + outcomes["green"]
    return {
        "red_rate": outcomes["red"] / known_outcomes if known_outcomes else None,
        "unknown_mutations": len(mine) - known_outcomes,
    }


def _gemini_columns(mine: list[dict]) -> dict:
    usage = [r["cost"].get("usage_delta", {}) for r in mine]
    known_usage = [u["delta"] for u in usage if u["status"] == "known"]
    return {
        "usage_percent": sum(known_usage) if known_usage else None,
        "unknown_usage_rows": sum(u["status"] == "unknown" for u in usage),
        # A refused Gemini pass reviewed nothing: it is counted in `refused_rows`, never
        # here, which holds only passes that read the diff and found nothing. A Claude
        # row's empty sidecar is `unknown`, so the column is n/a for them.
        "clean_rows": sum(
            _findings_state(r) == "known" and not r["findings"] for r in mine
        ),
    }


def _cost_columns(mine: list[dict]) -> dict:
    costs = [r["cost"] for r in mine]
    token_rows = [
        c["tokens"] for c in costs if c.get("tokens", {}).get("status") == "known"
    ]
    wall_rows = [
        c["wall_clock"]
        for c in costs
        if c.get("wall_clock", {}).get("status") == "known"
    ]
    return {
        "unknown_cost_rows": sum(
            any(
                c.get(f, {}).get("status") not in ("known", "not-applicable")
                for f in ("tokens", "wall_clock")
            )
            for c in costs
        ),
        "tokens": {k: sum(c[k] for c in token_rows) for k in TOKEN_KINDS}
        if token_rows
        else None,
        "wall_clock_seconds": sum(c["seconds"] for c in wall_rows)
        if wall_rows
        else None,
    }


def _type_columns(t: str, mine: list[dict], per_row: list) -> dict:
    skipped = sum(_findings_state(r) == "skipped" for r in mine)
    cols = {
        "type": t,
        "rows": len(mine),
        "unknown_finding_rows": sum(
            _findings_state(r) not in ("known", "not-applicable", "refused", "skipped")
            for r in mine
        ),
        "refused_rows": sum(_findings_state(r) == "refused" for r in mine),
    }
    if skipped or is_gemini(t):
        cols["skipped_rows"] = skipped
    if t in MUTATION_TYPES:
        cols.update(_mutation_columns(mine))
    else:
        cols.update(_review_columns(mine, per_row))
    if is_gemini(t):
        cols.update(_gemini_columns(mine))
    if t == AUDIT_TYPE:
        cols["audited_prs"] = sum(len(r.get("prs") or []) for r in mine)
    if t == "over-engineering":
        cols["cost_note"] = "inside standards"
    else:
        cols.update(_cost_columns(mine))
    return {**_TYPE_DEFAULTS, **cols}


def worker_join(rows: list[dict]) -> dict:
    """Reviewer greens joined to the worker's reds by target (repo, ticket, file,
    sha256 of `--old`): a reviewer green where the worker already showed red is one
    a worker mutation did not prevent. A green with no known target is counted
    apart, never joined by guess."""

    def key(r):
        return (r["repo"], r["ticket"], r["target"]["file"], r["target"]["old_sha256"])

    worker_red = {
        key(r)
        for r in rows
        if r["type"] == "worker-mutation"
        and r.get("outcome") == "red"
        and r["target"]["status"] == "known"
    }
    at_red = elsewhere = untargeted = 0
    for r in rows:
        if (
            r["type"] not in ("witness-mutation", "call-site-mutation")
            or r.get("outcome") != "green"
        ):
            continue
        t = r["target"]
        if t["status"] != "known":
            untargeted += 1
        elif key(r) in worker_red:
            at_red += 1
        else:
            elsewhere += 1
    return {
        "worker_red_targets": len(worker_red),
        "reviewer_greens_at_worker_red": at_red,
        "reviewer_greens_elsewhere": elsewhere,
        "reviewer_greens_untargeted": untargeted,
    }


def rounds_split(rows: list[dict]) -> dict:
    """Review rounds per ticket (the highest round of its axis rows that ran), split by whether
    the ticket has any worker-mutation row. A mean over no tickets is None, not zero."""
    rounds: dict[tuple, int] = {}
    for r in rows:
        if r["type"] in AXIS_TYPES and _findings_state(r) != "skipped":
            k = (r["repo"], r["ticket"])
            rounds[k] = max(rounds.get(k, 0), r["round"])
    worked = {(r["repo"], r["ticket"]) for r in rows if r["type"] == "worker-mutation"}

    def side(keys) -> dict:
        n, total = len(keys), sum(rounds[k] for k in keys)
        return {"tickets": n, "rounds": total, "mean": total / n if n else None}

    return {
        "with_worker_mutations": side([k for k in rounds if k in worked]),
        "without_worker_mutations": side([k for k in rounds if k not in worked]),
    }


def summarise(rows: list[dict]) -> dict:
    types = []
    present = {r["type"] for r in rows}
    for t in [t for t in REVIEW_TYPES if t in present]:
        mine = [r for r in rows if r["type"] == t]
        per_row = [(r, *_row_value(r)) for r in mine]
        types.append(_type_columns(t, mine, per_row))
    notes = [
        "Reviews before #1270 carry no mutation data: a review run earlier has no mutation rows, "
        "so a mutation type's counts start at that change and a type with no rows is left out, not shown as zero."
        + (
            ""
            if present & set(MUTATION_TYPES)
            else " No mutation rows are in this ledger yet."
        )
    ]
    return {
        "types": types,
        "notes": notes,
        "worker_join": worker_join(rows),
        "rounds_split": rounds_split(rows),
    }


def _cell(x, spec=""):
    return "n/a" if x is None else format(x, spec)


def _pct(x):
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _cost_cells(t: dict) -> list[str]:
    if t["cost_note"]:
        return [t["cost_note"]] * 2
    tokens = "n/a" if t["tokens"] is None else f"{sum(t['tokens'].values()):,}"
    wall = (
        "n/a" if t["wall_clock_seconds"] is None else f"{t['wall_clock_seconds']:.0f}s"
    )
    return [tokens, wall]


def cmd_report(args) -> int:
    try:
        rows = read_ledger(args.ledger)
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger: {e}", file=sys.stderr)
        return 2
    result = summarise(rows)
    if args.format == "json":
        print(json.dumps(result, indent=2))
        return 0
    print(
        "| type | rows | findings | value | unique share | leftover rate | dispute rate "
        "| unknown outcomes | unweighted | unknown-findings rows | unknown-cost rows "
        "| refused | skipped | clean passes | audited PRs | usage % | unknown usage | tokens | wall clock | red rate | unknown mutations |"
    )
    print(
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
    )
    for t in result["types"]:
        print(
            f"| {t['type']} | {t['rows']} | {_cell(t['findings'])} | {_cell(t['value'], '.2f')} | {_pct(t['unique_share'])} "
            f"| {_pct(t['leftover_rate'])} | {_pct(t['dispute_rate'])} | {_cell(t['unknown_outcomes'])} "
            f"| {_cell(t['unweighted'])} | {t['unknown_finding_rows']} | {t['unknown_cost_rows']} "
            f"| {t['refused_rows']} | {_cell(t['skipped_rows'])} | {_cell(t['clean_rows'])} | {_cell(t['audited_prs'])} "
            f"| {_cell(t['usage_percent'], 'g')} | {_cell(t['unknown_usage_rows'])} "
            f"| {' | '.join(_cost_cells(t))} | {_pct(t['red_rate'])} | {_cell(t['unknown_mutations'])} |"
        )
    print()
    j, sp = result["worker_join"], result["rounds_split"]
    print(
        f"worker-red targets: {j['worker_red_targets']}; reviewer greens at a worker-red target: "
        f"{j['reviewer_greens_at_worker_red']}, at another target: {j['reviewer_greens_elsewhere']}, "
        f"with no recorded target (rows before #2114 included): {j['reviewer_greens_untargeted']}"
    )
    for label, key in (
        ("with", "with_worker_mutations"),
        ("without", "without_worker_mutations"),
    ):
        side = sp[key]
        mean = "n/a" if side["mean"] is None else f"{side['mean']:.2f}"
        print(
            f"review rounds per ticket {label} worker mutations: {mean} "
            f"({side['rounds']} rounds over {side['tickets']} tickets)"
        )
    print()
    for note in result["notes"]:
        print(note)
    return 0
