"""The names and row shapes every ledger module shares."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_cache import REVIEWS_ROOT

DEFAULT_LEDGER = REVIEWS_ROOT / "ledger.jsonl"


DEFAULT_TRANSCRIPTS = Path.home() / ".claude" / "projects"


TOKEN_KINDS = ("input", "output", "cache_write", "cache_read")


# Report order. Mutation rows come from `append` only.
REVIEW_TYPES = (
    "standards",
    "spec",
    "correctness",
    "over-engineering",
    "verification",
    "witness-mutation",
    "call-site-mutation",
    "gemini-gate",
    "gemini-audit",
    "worker-mutation",
)


MUTATION_TYPES = ("witness-mutation", "call-site-mutation", "worker-mutation")


GATE_TYPE = "gemini-gate"


AUDIT_TYPE = "gemini-audit"


# What `migrate` moves out: the family of the pass this one replaced.
ARCHIVED_PREFIX = "codex-"


ARCHIVED_NAME = ARCHIVED_PREFIX.rstrip("-").title()


def is_gemini(row_type) -> bool:
    """Whether a row type is a Gemini run: the pass or the audit. The one test of the family, so a
    Gemini type is never a Claude reviewer in one place and Gemini in another."""
    return str(row_type).startswith("gemini-")


VALUE_OUTCOMES = ("fixed", "filed", "moved")


_NOT_APPLICABLE = {
    "status": "not-applicable",
    "reason": "Gemini only; this is a Claude reviewer",
}


_INSIDE_STANDARDS = {
    "status": "inside-standards",
    "reason": "over-engineering is written by the standards run; its cost is in that row",
}


_GEMINI_TOKENS = {
    "status": "not-applicable",
    "reason": "Gemini is costed in wall clock and usage share",
}


def not_launched_cost(what: str) -> dict:
    """The cost of a review that never started (an axis skip, and the retired Gemini pass's skip
    rows before it): zero wall clock and a known zero usage change."""
    return {
        "tokens": dict(_GEMINI_TOKENS),
        "wall_clock": {"status": "known", "seconds": 0},
        "usage_delta": {
            "status": "known",
            "delta": 0,
            "reason": f"the {what} was not launched",
        },
    }


def unknown_cost(reason: str) -> dict:
    return {
        "tokens": {"status": "unknown", "reason": reason},
        "wall_clock": {"status": "unknown", "reason": reason},
        "usage_delta": dict(_NOT_APPLICABLE),
    }


def sidecar_digest(path: Path | str) -> str:
    """The sha256 of a findings sidecar's bytes: what an appended axis row records as
    `sidecar_sha256`, and what `implement/fix_check_findings.py` matches against the
    file on disk."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _norm_repo(name: str) -> str:
    """Claude Code writes `_` and `.` in a path as `-`, so a project directory cannot tell them apart."""
    return re.sub(r"[_.]", "-", name)


def new_row(
    row_id,
    repo,
    tickets,
    row_type,
    rnd,
    run_id,
    findings,
    findings_status,
    sources,
    *,
    model=None,
    cost=None,
    mappings=(),
    origin="harvest",
    own_keys=None,
) -> dict:
    """A ledger row: the one place its shape is written. `own_keys` holds the keys only one kind
    of row carries (a mutation row's `mutation_id` and `outcome`)."""
    return {
        "row_id": row_id,
        "origin": origin,
        "repo": repo,
        "pr": None,
        "ticket": tickets[0] if tickets else None,
        "tickets": tickets,
        "type": row_type,
        "round": rnd,
        "run_id": run_id,
        "model": model,
        "findings": findings,
        "cost": cost,
        "status": {
            "fields": {
                "pr": {
                    "status": "unknown",
                    "reason": "not in the sidecars or the transcripts",
                },
                "model": {"status": "known"}
                if model
                else {
                    "status": "unknown",
                    "reason": "not in the sidecars or the transcripts",
                },
                "findings": findings_status,
            },
            "sources": sources,
            "mappings": [{"from": m.source, "to": m.to} for m in mappings],
        },
        **(own_keys or {}),
    }


def _dict_line(raw: str):
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


CORRECTION_TYPE = "correction"


APPEND_TYPES = ("standards", "spec", "correctness", "verification")


# The reviews a caller may switch off and record as skipped (the ablation): the axes, not the
# verification pass, which no worker runs any more.
SKIPPABLE_AXES = ("standards", "spec", "correctness")


# The reviews whose row is kept when its cost cannot be attributed.
AXIS_TYPES = ("standards", "spec", "correctness")


REVIEWER_TYPES = (*APPEND_TYPES, "over-engineering")


MUTATION_OUTCOMES = ("red", "green", "unknown")


# What a worker does with a green of its own mutation (#2114), and the row type that records it.
DISPOSITION_TYPE = "worker-disposition"


DISPOSITIONS = ("strengthened", "rewrote", "accepted")


def _findings_field(row: dict) -> dict | None:
    """The row's status record for its findings: `_keep_known`, `summarise` and the escapes count
    read it by this name."""
    return row["status"]["fields"].get("findings")


def _findings_state(row: dict) -> str:
    return _findings_field(row)["status"]
