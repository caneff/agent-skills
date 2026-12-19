"""`report`: summarise, columns, rendering."""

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


def _row_value(row: dict, weights: dict, split: str) -> tuple[float, int]:
    """(weighted value, findings whose severity has no weight) of one row."""
    value, unweighted = 0.0, 0
    for f in row["findings"]:
        if f["outcome"] not in VALUE_OUTCOMES or f["overlap"] == "restated":
            continue
        weight = weights.get(f["severity"])
        if weight is None:
            unweighted += 1
            continue
        value += weight / (f["k"] if split == "1/k" else 1)
    return value, unweighted


def _row_dollars(row: dict, prices: dict | None) -> float | None:
    """Dollars of one row from its token kinds and its model's price per million tokens, or
    None when the tokens are unknown or the model has no price."""
    tokens = row["cost"].get("tokens", {})
    price = (prices or {}).get(row.get("model"))
    if (
        tokens.get("status") != "known"
        or not isinstance(price, dict)
        or not all(isinstance(price.get(k), (int, float)) for k in TOKEN_KINDS)
    ):
        return None
    return sum(tokens[k] * price[k] for k in TOKEN_KINDS) / 1_000_000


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
    "dollars": None,
    "unpriced_rows": 0,
    "value_per_dollar": None,
}


def _review_columns(mine: list[dict], per_row: list) -> dict:
    """Every type that holds findings: their count, value, shares and rates."""
    findings = [f for r in mine for f in r["findings"]]
    value, unweighted = (
        sum(v for _, v, _, _ in per_row),
        sum(u for _, _, u, _ in per_row),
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
    # The red rate leaves the `unknown` outcomes out, like the finding rates; they are counted beside it.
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
        # Usage change in percentage points over the passes whose change is known; the rest are
        # counted beside it, never added as zero.
        "usage_percent": sum(known_usage) if known_usage else None,
        "unknown_usage_rows": sum(u["status"] == "unknown" for u in usage),
        # A refused Gemini pass (usage limit, failed run) found nothing because it reviewed nothing:
        # counted in `refused_rows`, never here, which holds only Gemini passes that read the diff and
        # found no finding; a Claude row's empty sidecar is `unknown`, so that column is n/a for them.
        "clean_rows": sum(
            _findings_state(r) == "known" and not r["findings"] for r in mine
        ),
    }


def _cost_columns(t: str, mine: list[dict], per_row: list, oe_value: dict) -> dict:
    costs = [r["cost"] for r in mine]
    token_rows = [
        c["tokens"] for c in costs if c.get("tokens", {}).get("status") == "known"
    ]
    wall_rows = [
        c["wall_clock"]
        for c in costs
        if c.get("wall_clock", {}).get("status") == "known"
    ]
    priced = [(r, v, d) for r, v, _, d in per_row if d is not None]
    # Value per dollar divides only the value of rows whose cost and findings are both
    # known by those rows' dollars: an unknown row is left out, never counted as free.
    rated = []
    for r, v, d in priced:
        if _findings_state(r) == "known":
            # Over-engineering cost is inside its standards row's dollars, so its value joins the numerator.
            oe = (
                oe_value.pop((r["repo"], r["ticket"], r["round"]), 0.0)
                if t == "standards"
                else 0.0
            )
            rated.append((v + oe, d))
    rated_dollars = sum(d for _, d in rated)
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
        "dollars": round(sum(d for _, _, d in priced), 4) if priced else None,
        "unpriced_rows": sum(
            1
            for r, _, _, d in per_row
            if r["cost"].get("tokens", {}).get("status") == "known" and d is None
        ),
        "value_per_dollar": round(sum(v for v, _ in rated) / rated_dollars, 4)
        if rated_dollars
        else None,
    }


def _type_columns(t: str, mine: list[dict], per_row: list, oe_value: dict) -> dict:
    """One type's report row: the columns of its family laid over the defaults."""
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
        cols.update(_cost_columns(t, mine, per_row, oe_value))
    return {**_TYPE_DEFAULTS, **cols}


def worker_join(rows: list[dict]) -> dict:
    """Reviewer greens (witness and call-site mutations) joined to the worker's reds by target,
    (repo, ticket, file, sha256 of `--old`): a reviewer green at a target the worker already showed red is the
    one a worker mutation did not prevent. A green with no known target is counted apart, never
    joined by guess."""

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


def summarise(
    rows: list[dict], weights: dict, split: str, prices: dict | None = None
) -> dict:
    types = []
    oe_value: dict[tuple, float] = {}
    for r in rows:
        if r["type"] == "over-engineering":
            key = (r["repo"], r["ticket"], r["round"])
            oe_value[key] = oe_value.get(key, 0.0) + _row_value(r, weights, split)[0]
    present = {r["type"] for r in rows}
    for t in [t for t in REVIEW_TYPES if t in present]:
        mine = [r for r in rows if r["type"] == t]
        per_row = [
            (r, *_row_value(r, weights, split), _row_dollars(r, prices)) for r in mine
        ]
        types.append(_type_columns(t, mine, per_row, oe_value))
    notes = []
    notes.append(
        "Reviews before #1270 carry no mutation data: a review run earlier has no mutation rows, "
        "so a mutation type's counts start at that change and a type with no rows is left out, not shown as zero."
        + (
            ""
            if present & set(MUTATION_TYPES)
            else " No mutation rows are in this ledger yet."
        )
    )
    notes.extend(
        f"{t['type']}: {t['unpriced_rows']} row(s) have tokens but no price for their model; "
        "left out of dollars and value per dollar, not counted as free."
        for t in types
        if prices is not None and t["unpriced_rows"]
    )
    if prices is None:
        notes.append(
            "No price table: dollars and value per dollar are n/a, not zero (pass --prices)."
        )
    return {
        "types": types,
        "notes": notes,
        "worker_join": worker_join(rows),
        "rounds_split": rounds_split(rows),
    }


def _cell(x, spec=""):
    """A count or value cell; n/a when the type has none (a mutation type holds no findings)."""
    return "n/a" if x is None else format(x, spec)


def _pct(x):
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _cost_cells(t: dict) -> list[str]:
    if t["cost_note"]:
        return [t["cost_note"]] * 3 + ["n/a"]
    tokens = "n/a" if t["tokens"] is None else f"{sum(t['tokens'].values()):,}"
    wall = (
        "n/a" if t["wall_clock_seconds"] is None else f"{t['wall_clock_seconds']:.0f}s"
    )
    dollars = "n/a" if t["dollars"] is None else f"${t['dollars']:.2f}"
    vpd = "n/a" if t["value_per_dollar"] is None else f"{t['value_per_dollar']:.4f}"
    return [tokens, wall, dollars, vpd]


def cmd_report(args) -> int:
    try:
        rows = read_ledger(args.ledger)
        prices = json.loads(args.prices.read_text()) if args.prices else None
        if prices is not None and not isinstance(prices, dict):
            raise ValueError(
                f"{args.prices}: a price table is a JSON object of model -> prices"
            )
    except (FileNotFoundError, ValueError) as e:
        print(f"review_ledger: {e}", file=sys.stderr)
        return 2
    weights = json.loads(args.weights.read_text()) if args.weights else DEFAULT_WEIGHTS
    result = summarise(rows, weights, args.split, prices)
    if args.format == "json":
        print(json.dumps(result, indent=2))
        return 0
    print(
        "| type | rows | findings | value | unique share | leftover rate | dispute rate "
        "| unknown outcomes | unweighted | unknown-findings rows | unknown-cost rows "
        "| refused | skipped | clean passes | audited PRs | usage % | unknown usage | tokens | wall clock | dollars | value per dollar | red rate | unknown mutations |"
    )
    print(
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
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
