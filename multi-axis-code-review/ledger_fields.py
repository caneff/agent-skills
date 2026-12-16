"""Mutation and usage fields: what a status file, a captured output, a token list or a usage reading says."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_schema import AXIS_TYPES, MUTATION_OUTCOMES, MUTATION_TYPES, TOKEN_KINDS

# A mutant killed at its time limit (#1854) or its memory cap (#2904): the status file says
# `red (timeout)` or `red (oom)`; the row's outcome is `red`, and `timeout: true` or `oom: true`
# records why. The value is the row key and the reason a test name may be missing.
KILL_WORDS = {
    "red (timeout)": (
        "timeout",
        "killed at the time limit before any test named itself",
    ),
    "red (oom)": ("oom", "killed at the memory cap before any test named itself"),
}
_KILL_REASONS = dict(KILL_WORDS.values())


_MUTATION_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


_PREDATES = "row written before #2114 recorded this"


_NO_DISPOSITION = "no disposition recorded for this green"


# A red whose output says the module never loaded (defect class 3): not the assertion.
# Wider than witness-check.sh's Python pattern on purpose (its header says why).
_LOAD_FAILURE_RE = re.compile(
    r"ERROR collecting|ModuleNotFoundError|ImportError|SyntaxError|ERR_MODULE_NOT_FOUND|Cannot find (?:module|package)"
)


# One pattern per runner whose failing-test line the repo's suites print; the first match wins.
_FAILING_TEST_RES = (
    re.compile(r"^FAILED (\S+)", re.M),  # pytest
    re.compile(r"^not ok \d+ - (.+)$", re.M),  # TAP
    re.compile(r"^\s*[\u2716\u2718] (.+?)(?: \(\d.*)?$", re.M),  # node:test
    re.compile(r"^--- FAIL: (\S+)", re.M),  # go test
    re.compile(r"^test (\S+) \.\.\. FAILED$", re.M),  # cargo
    re.compile(r"^FAIL: (.+)$", re.M),  # this repo's shell suites
)


def _unknown_field(reason: str) -> dict:
    return {"status": "unknown", "reason": reason}


def failing_test_of(output: str | None, killed_by: str | None = None) -> dict:
    """The failing test a red mutation's captured output names, as a status record: its `name`,
    or `unknown` with the reason. A red from a module that failed to load is told apart from an
    assertion by its reason, so it never reads as a test that caught the mutation."""
    if output is None:
        return _unknown_field("no --output-file was given")
    # A load failure anywhere in the output wins over a test line: a module that failed to load
    # makes every test in it fail, and that red says nothing about the test's own assertion.
    if _LOAD_FAILURE_RE.search(output):
        return _unknown_field(
            "import or collection error in the output, not an assertion"
        )
    for pat in _FAILING_TEST_RES:
        if m := pat.search(output):
            return {"status": "known", "name": m.group(1).strip()}
    if killed_by in _KILL_REASONS:
        return _unknown_field(_KILL_REASONS[killed_by])
    return _unknown_field("the output names no failing test")


def _failing_test_field(
    outcome: str, output: str | None, killed_by: str | None
) -> dict:
    """A new mutation row's `failing_test`: read from the output for a red, not-applicable for
    a green, unknown when the outcome is."""
    if outcome == "red":
        return failing_test_of(output, killed_by)
    if outcome == "green":
        return {"status": "not-applicable", "reason": "only a red names a failing test"}
    return _unknown_field("the mutation's outcome is unknown")


def _tokens_arg(text: str | None, row_type: str) -> dict:
    """A mutation row's token cost. Only a worker's mutation pass has its own (the others stay
    with the correctness reviewer); a worker row given none is `unknown`, never zero."""
    if row_type != "worker-mutation":
        return {
            "status": "not-applicable",
            "reason": "a mutation's tokens stay with the correctness reviewer, or with the worker for worker-mutation",
        }
    if text is None:
        return _unknown_field(
            "no --tokens reading was given for the worker's mutation pass"
        )
    parts = text.split(",")
    if len(parts) != len(TOKEN_KINDS) or not all(p.strip().isdigit() for p in parts):
        raise ValueError(
            f"--tokens takes {','.join(TOKEN_KINDS)} as {len(TOKEN_KINDS)} whole numbers, got {text!r}"
        )
    return {
        "status": "known",
        **{k: int(p) for k, p in zip(TOKEN_KINDS, parts, strict=True)},
    }


def with_mutation_fields(row: dict) -> dict:
    """A mutation row with the #2114 fields present: one written before them reads each as
    `unknown`, never empty or zero. A worker green with no disposition recorded reads `unknown`."""
    if row.get("type") not in MUTATION_TYPES:
        return row
    row = dict(row)
    predates = "target" not in row
    for f in ("target", "failing_test", "disposition"):
        row.setdefault(f, _unknown_field(_PREDATES))
    if predates and row["type"] == "worker-mutation":
        row["cost"] = {**row.get("cost", {}), "tokens": _unknown_field(_PREDATES)}
    if (
        row["type"] == "worker-mutation"
        and row.get("outcome") == "green"
        and row["disposition"].get("status") == "not-applicable"
    ):
        row["disposition"] = _unknown_field(_NO_DISPOSITION)
    return row


def _unknown_cost_why(row: dict) -> str | None:
    """Why a row cannot be appended: the cost source it was read from is missing or unreadable.
    A review axis is appended anyway with that cost `unknown` and its reason: the review ran,
    and `report` counts it beside the known costs, never as zero; dropping the row would hide
    the review. (An over-engineering row's cost is always inside its standards row's, so it
    is never unknown.)"""
    if row["type"] in AXIS_TYPES:
        return None
    for cost_field in ("tokens", "wall_clock"):
        c = row["cost"][cost_field]
        if c["status"] == "unknown":
            return f"cost source missing ({cost_field}): {c['reason']}"
    return None


def decode_status(text: str) -> str:
    """A status file's outcome: one of the words `red`, `green`, `unknown`. The witness-check
    recipe writes the word, the one home of the exit-status mapping; anything else, an empty
    file and a raw exit status included, is `unknown`, never a pass or a red."""
    word = text.strip()
    return word if word in MUTATION_OUTCOMES else "unknown"


def read_status(text: str) -> tuple[str, str | None]:
    """A status file's (outcome, killed_by): the witness check writes `red (timeout)` or
    `red (oom)` for a mutant killed at its time limit (#1854) or memory cap (#2904), which is
    outcome `red` with killed_by `timeout` or `oom`, the row key set true. Any other word,
    `unknown (no memory)` included, goes through `decode_status`."""
    word = text.strip()
    if word in KILL_WORDS:
        return "red", KILL_WORDS[word][0]
    return decode_status(text), None


def _finite_nonneg(text) -> float | None:
    """`text` as a finite number of at least zero, or None."""
    try:
        x = float(text)
    except (TypeError, ValueError):
        return None
    return x if 0 <= x < float("inf") else None


def _parse_usage(text) -> tuple[tuple[float, int] | None, str]:
    """((percent, window reset time), why not) from one usage reading as `gemini-usage-gate.py
    --percent` prints it: `<percent> <resetsAt>`. The reset time names the window, so two
    readings of different windows are never subtracted."""
    parts = text.split() if isinstance(text, str) else []
    pct = _finite_nonneg(parts[0]) if len(parts) == 2 else None
    resets = _finite_nonneg(parts[1]) if len(parts) == 2 else None
    if pct is None or resets is None:
        return None, "missing" if text is None else f"unreadable {text!r}"
    return (pct, int(resets)), ""


def _usage_delta(before_text, after_text) -> dict:
    """The usage change of a pass in percentage points of the window both readings name, or
    `unknown` with the reason: a missing or failed reading on either side is never a zero, and
    neither is a pair from two windows, or a window that reset under the pass. A 0% before-reading
    names no window and is compared by percent alone."""
    (before, bwhy), (after, awhy) = _parse_usage(before_text), _parse_usage(after_text)
    if before is None or after is None:
        return {
            "status": "unknown",
            "reason": "; ".join(
                f"{name} reading {why}"
                for name, why in (("before", bwhy), ("after", awhy))
                if why
            ),
        }
    # A reading at 0% names no started window, so its `resetsAt` moves with the clock (#1552): it is
    # no evidence of a different window, and the pass's cost is what the after-reading shows.
    if before[0] > 0 and before[1] != after[1]:
        return {
            "status": "unknown",
            "before": before[0],
            "after": after[0],
            "reason": "the readings name different windows: the worst window changed or reset during the pass",
        }
    if after[0] < before[0]:
        return {
            "status": "unknown",
            "before": before[0],
            "after": after[0],
            "reason": f"usage fell from {before[0]:g} to {after[0]:g} within one window",
        }
    return {
        "status": "known",
        "before": before[0],
        "after": after[0],
        "delta": round(after[0] - before[0], 4),
    }
