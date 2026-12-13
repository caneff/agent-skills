"""Harvest of the retired Gemini pass's records."""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_fields import _usage_delta
from ledger_outcomes import (
    Joined,
    Mapping,
    _finding_entry,
    _RepoHarvest,
    _split_outcome,
    normalise_outcome,
)
from ledger_schema import _GEMINI_TOKENS, GATE_TYPE, new_row

# A Gemini pass record is `gemini-adversarial-<n>-<phase>.json`; only the `gate` phase has a review
# type.
_GEMINI_PHASE = "gate"


_GEMINI_FINDING_RE = re.compile(r"^- \[(\w+)\] (.+)$")


_GEMINI_FILE_RE = re.compile(r"^(.*?) \(([^()\s]+?)(?::\d[\d,\-\u2013]*)?\)$")


def parse_gemini_out(text: str) -> tuple[list[dict] | None, str]:
    """(findings, why) from a Gemini `.out`: `- [severity] title (file:lines)` lines under
    `Findings:`. `[]` only when the output says `No material findings`; anything the parser
    cannot read is (None, why), never an empty list."""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.strip() == "Findings:"), None
    )
    if start is None:
        if any(line.startswith("No material findings") for line in lines):
            return [], ""
        return (
            None,
            "no Findings section and no 'No material findings' line in the .out",
        )
    found, bad = [], 0
    for line in lines[start + 1 :]:
        if line.strip() == "Next steps:":
            break
        if not line.startswith("- "):
            continue
        m = _GEMINI_FINDING_RE.match(line)
        if not m:
            bad += 1
            continue
        title, file = m.group(2), ""
        fm = _GEMINI_FILE_RE.match(title)
        if fm:
            title, file = fm.group(1), fm.group(2)
        found.append({"severity": m.group(1), "file": file, "title": title})
    if bad or not found:
        return None, (
            f"{bad} finding line(s) in the .out do not read as '- [severity] title'"
            if bad
            else "the Findings section holds no '- [severity] title' line"
        )
    return found, ""


def _gemini_labels(findings: list[dict]) -> list[list[str]]:
    """The labels each finding may be recorded under in a dispositions sidecar: its 1-based
    position, and its severity's initial with its 1-based position among that severity."""
    seen: Counter = Counter()
    out = []
    for n, f in enumerate(findings, 1):
        seen[f["severity"]] += 1
        out.append([str(n), f"{f['severity'][:1].upper()}{seen[f['severity']]}"])
    return out


def _gemini_wall(rec: dict) -> dict:
    try:
        lo, hi = (datetime.fromisoformat(rec[k]) for k in ("started", "completed"))
        lo, hi = (t if t.tzinfo else t.replace(tzinfo=UTC) for t in (lo, hi))
    except (KeyError, TypeError, ValueError):
        return {
            "status": "unknown",
            "reason": "record has no parseable started and completed",
        }
    if hi < lo:
        return {"status": "unknown", "reason": "record completed before it started"}
    return {
        "status": "known",
        "start": rec["started"],
        "end": rec["completed"],
        "seconds": round((hi - lo).total_seconds(), 3),
    }


def _session_tokens(rec: dict) -> dict:
    """The row key of a Gemini record's token totals, as the record holds them; none for a
    record from before they were kept."""
    return {"session_tokens": rec["tokens"]} if "tokens" in rec else {}


def _gemini_run_status(
    status: object, out: str | None
) -> tuple[list[dict] | None, dict]:
    """(the findings, or None; the findings status) of one Gemini run, from its record's exit
    `status` and its `.out` text (None when there is none). A status that is not an int is unknown
    whether it finished; a non-zero one is a refusal: no findings, never a pass that found nothing."""
    if not isinstance(status, int) or isinstance(status, bool):
        return None, {
            "status": "refused",
            "reason": "the record has no status, or one that is not an integer: whether the run finished is unknown",
        }
    if status != 0:
        err = re.search(r"Gemini error: (.*)", out or "")
        detail = (
            err.group(1).strip()[:200]
            if err
            else (
                "no .out beside the record"
                if out is None
                else "no error line in the .out"
            )
        )
        return None, {"status": "refused", "reason": f"exit status {status}: {detail}"}
    if out is None:
        return None, {"status": "unknown", "reason": "record has no .out beside it"}
    parsed, why = parse_gemini_out(out)
    return parsed, {"status": "unknown", "reason": why} if parsed is None else {
        "status": "known"
    }


def _ticket_groups(dispositions: dict[str, dict], ticket: int) -> list[str]:
    """The dispositions groups (`1016`, `975-983`) that cover a ticket."""
    return [g for g in sorted(dispositions) if str(ticket) in g.split("-")]


def _read_gemini_record(path: Path, ticket: int, phase: str) -> dict | None:
    """The record at `path` when it is readable and agrees with its file name's ticket and phase
    and carries an int exit status, else None."""
    try:
        rec = json.loads(path.read_text())
    except (ValueError, OSError):
        return None
    if (
        isinstance(rec, dict)
        and isinstance(rec.get("status"), int)
        and not isinstance(rec["status"], bool)
        and rec.get("ticket") == ticket
        and rec.get("phase") == phase
    ):
        return rec
    return None


def _join_gemini_finding(
    labels: tuple,
    groups: list[str],
    state: _RepoHarvest,
    credited: dict[tuple, str],
    stem: str,
    row_mappings: list[Mapping],
) -> Joined:
    """The outcome one Gemini finding takes from the dispositions: a whole `gemini-gate-<label>` id
    or its two halves, credited to this record alone. No line, two labels naming it, or a line
    another finding already took is `unknown`."""
    # (label, group, the dispositions ids it takes): a whole id, or the two halves of a split one.
    hits = []
    for label in labels:
        fid = f"{GATE_TYPE}-{label}"
        for g in groups:
            if fid in state.dispositions[g]:
                hits.append((label, g, (fid,)))
            elif (
                fid + "a" in state.dispositions[g] or fid + "b" in state.dispositions[g]
            ):
                hits.append((label, g, (fid + "a", fid + "b")))
    if not hits:
        return Joined.unknown(
            f"no dispositions line {GATE_TYPE}-{labels[0]} or -{labels[1]}"
        )
    if len(hits) > 1:
        return Joined.unknown(
            f"labels {' and '.join(h[0] for h in hits)} both name this finding"
        )
    label, g, ids = hits[0]
    taken = [i for i in ids if (g, i) in credited]
    if taken:
        return Joined.unknown(f"{taken[0]} already credits {credited[(g, taken[0])]}")
    credited.update({(g, i): stem for i in ids})
    state.joined.update((g, i) for i in ids)
    outcome = (
        normalise_outcome(state.dispositions[g][ids[0]])
        if len(ids) == 1
        else _split_outcome(f"{GATE_TYPE}-{label}", state.dispositions[g])
    )
    if not label.isdigit():
        state.facts.tally(
            Mapping(f"gemini label {label[0]}<k>", "k-th finding of that severity"),
            row_mappings,
        )
    state.facts.tally(outcome.mapping, row_mappings)
    return outcome


def harvest_gemini(
    repo_dir: Path, repo: str, names: list[str], state: _RepoHarvest
) -> list[dict]:
    """One row per `gemini-adversarial-<n>-<phase>.json` in a repo's cache directory. Findings
    come from the `.out`, outcomes from `gemini-gate-<label>` lines of the ticket's own
    dispositions sidecar, or from its two halves `<id>a` and `<id>b` (`_split_outcome`); the PR
    body's prose is not read. A finding with no such line is `unknown`. A line credits one
    finding: a second claimant is `unknown`. A record with a non-zero status is a refusal: no
    findings, never a pass that found nothing."""
    rows = []
    credited: dict[tuple, str] = {}
    for name in sorted(names):
        m = re.fullmatch(r"gemini-adversarial-(\d+)-(.+)\.json", name)
        if not m:
            continue
        where = f"{repo_dir.name}/{name}"
        rec = _read_gemini_record(repo_dir / name, int(m.group(1)), m.group(2))
        if rec is None:
            state.facts.skipped.append(
                f"{where}: record is unreadable or disagrees with its file name"
            )
            continue
        if rec["phase"] != _GEMINI_PHASE:
            state.facts.unharvested.append(
                f"{where} (phase {rec['phase']!r} has no review type)"
            )
            continue
        row_mappings: list[Mapping] = []
        ticket, stem = rec["ticket"], name.removesuffix(".json")
        out_path = repo_dir / (stem + ".out")
        out = out_path.read_text(errors="replace") if out_path.exists() else None
        sources = [where] + ([f"{repo_dir.name}/{stem}.out"] if out is not None else [])
        own_keys = {"exit_status": rec["status"], **_session_tokens(rec)}
        findings: list[dict] = []
        parsed, fstatus = _gemini_run_status(rec["status"], out)
        if fstatus["status"] == "refused":
            own_keys["refusal"] = fstatus["reason"]
        else:
            groups = _ticket_groups(state.dispositions, ticket)
            for k, (f, labels) in enumerate(
                zip(parsed or [], _gemini_labels(parsed or []), strict=True), 1
            ):
                joined_outcome = _join_gemini_finding(
                    labels, groups, state, credited, stem, row_mappings
                )
                findings.append(
                    _finding_entry(
                        f"{GATE_TYPE}-{k}",
                        f["severity"],
                        joined_outcome,
                        f["file"],
                        f["title"],
                    )
                )
            if findings:
                sources += [f"{repo_dir.name}/dispositions-{g}.jsonl" for g in groups]
        rows.append(
            new_row(
                f"{repo}/{ticket}/{GATE_TYPE}/1/{stem}",
                repo,
                [ticket],
                GATE_TYPE,
                1,
                stem,
                findings,
                fstatus,
                sources,
                cost={
                    "tokens": dict(_GEMINI_TOKENS),
                    "wall_clock": _gemini_wall(rec),
                    "usage_delta": _usage_delta(
                        rec.get("usage_before"), rec.get("usage_after")
                    ),
                },
                mappings=row_mappings,
                own_keys=own_keys,
            )
        )
    return rows
