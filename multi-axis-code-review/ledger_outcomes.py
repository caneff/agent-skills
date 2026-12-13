"""Outcome joining and overlap: sidecar names, disposition labels, matching findings across reviewers."""

from __future__ import annotations

import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "docs" / "research"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ledger_schema import VALUE_OUTCOMES, is_gemini
from tally_review_axes import ALL_AXES, OUTCOME_DETAIL_FIELD

# Drifted label -> canonical outcome, plus whether it flags a partial fix.
PARTIAL_LABELS = {"partial": "fixed", "fixed-partial": "fixed"}


NOT_FIXED_LABELS = ("not-fixed", "not_fixed")


# A not-fixed row is a dispute when its own words say the finding was wrong,
# and a leftover when they say the fix did not land; no words at all is unknown.
DISPUTE_MARKERS = (
    "dispute",
    "false positive",
    "unreachable",
    "not a bug",
    "by design",
    "wontfix",
)


# Two findings on one ticket are the same finding when their files are equal
# and the word sets of their normalised titles overlap at least this much.
TITLE_MATCH_JACCARD = 0.5


# Every findings and dispositions sidecar name the harvest reads: beyond the
# plain `findings-<axis>-<n>` and `dispositions-<n>`, the verification axis, a
# multi-ticket clump (`975-983`) and a round suffix (`-r2`, `-round1`). A name
# matching neither is listed, never dropped.
_FINDINGS_NAME_RE = re.compile(
    rf"^findings-({'|'.join(ALL_AXES)}|verify|verification)-(\d+(?:-\d+)*?)(?:-(?:r|round)(\d+))?\.jsonl$"
)


_DISPOSITIONS_NAME_RE = re.compile(r"^dispositions-(\d+(?:-\d+)*)\.jsonl$")


_OE_ID_RE = re.compile(r"^(?:r\d+-)?OE\d")


_ROUND_ID_RE = re.compile(r"^r(\d+)-")


class Mapping(NamedTuple):
    """A label the harvest rewrote: what it read and what it took it for."""

    source: str
    to: str


class Joined(NamedTuple):
    """One finding's joined outcome, with the mapping that produced it, if any."""

    outcome: str
    partial: bool
    status: dict
    mapping: Mapping | None = None

    @classmethod
    def unknown(cls, reason: str, mapping: Mapping | None = None) -> Joined:
        return cls("unknown", False, {"status": "unknown", "reason": reason}, mapping)


def normalise_outcome(disp: dict) -> Joined:
    """The joined outcome of one dispositions line."""
    label = disp.get("outcome")
    if not isinstance(label, str):
        return Joined.unknown(
            f"unmapped outcome {label!r}", Mapping(repr(label), "unknown")
        )
    if label in OUTCOME_DETAIL_FIELD:
        return Joined(label, False, {"status": "known"})
    if label in PARTIAL_LABELS:
        return Joined(
            PARTIAL_LABELS[label],
            True,
            {"status": "known"},
            Mapping(label, "fixed+partial"),
        )
    if label in NOT_FIXED_LABELS:
        words = " ".join(str(disp.get(k) or "") for k in ("reason", "text")).lower()
        if not words.strip():
            return Joined.unknown(
                f"{label!r} carries no reason or text to read",
                Mapping(label, "unknown"),
            )
        to = "disputed" if any(m in words for m in DISPUTE_MARKERS) else "leftover"
        return Joined(to, False, {"status": "known"}, Mapping(label, to))
    return Joined.unknown(f"unmapped outcome {label!r}", Mapping(label, "unknown"))


def _tokens(title: str) -> frozenset:
    return frozenset(re.findall(r"[a-z0-9]+", title.lower()))


def _same_file(a: str, b: str) -> bool:
    return a.removeprefix("./") == b.removeprefix("./")


def titles_match(a: dict, b: dict) -> bool:
    ta, tb = _tokens(a["title"]), _tokens(b["title"])
    if not (ta and tb and _same_file(a["file"], b["file"])):
        return False
    return len(ta & tb) / len(ta | tb) >= TITLE_MATCH_JACCARD


def _reviewer(row_type: str) -> str:
    """The reviewer that wrote a row: OE findings come from the standards run, and a Gemini
    pass and the audit are one reviewer."""
    return (
        "standards"
        if row_type == "over-engineering"
        else "gemini"
        if is_gemini(row_type)
        else row_type
    )


class MatchSide(NamedTuple):
    """One finding of an overlap match, with the review type that raised it."""

    type: str
    id: str
    title: str


def mark_overlap(
    rows: list[dict], matches: list[dict], restatements: list[dict]
) -> None:
    """Set overlap/k on every finding; append each cross-reviewer match to `matches`. Findings
    group by (repo, ticket), because harvested rows carry no PR number. The verification pass is
    not a reviewer here: it never shares a round-1 finding's credit. A verification finding that
    matches a finding of another reviewer is a restatement (`overlap: restated`, no credit,
    listed in `restatements`) and leaves the round-1 finding unique; one it raises new is
    unique."""
    by_ticket: dict[tuple, list[tuple[dict, dict]]] = {}
    for row in rows:
        for f in row["findings"]:
            by_ticket.setdefault((row["repo"], row["ticket"]), []).append((row, f))
    for (repo, ticket), items in sorted(by_ticket.items()):
        parent = list(range(len(items)))

        def find(i, parent=parent):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        restated = set()
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                (ri, fi), (rj, fj) = items[i], items[j]
                if _reviewer(ri["type"]) == _reviewer(rj["type"]) or not titles_match(
                    fi, fj
                ):
                    continue
                pair = {
                    "repo": repo,
                    "ticket": ticket,
                    "file": fi["file"],
                    "a": MatchSide(ri["type"], fi["id"], fi["title"]),
                    "b": MatchSide(rj["type"], fj["id"], fj["title"]),
                }
                if "verification" in (ri["type"], rj["type"]):
                    restated.add(i if ri["type"] == "verification" else j)
                    restatements.append(pair)
                else:
                    parent[find(i)] = find(j)
                    matches.append(pair)
        clusters: dict[int, set] = {}
        for i, (row, _) in enumerate(items):
            if row["type"] != "verification":
                clusters.setdefault(find(i), set()).add(_reviewer(row["type"]))
        for i, (row, f) in enumerate(items):
            if row["type"] == "verification":
                f["overlap"], f["k"] = ("restated" if i in restated else "unique"), 1
            else:
                k = len(clusters[find(i)])
                f["overlap"], f["k"] = ("shared" if k > 1 else "unique"), k


def findings_name(name: str):
    """(axis, ticket group, round from the name) or None."""
    m = _FINDINGS_NAME_RE.match(name)
    return (m.group(1), m.group(2), int(m.group(3) or 1)) if m else None


def _dispositions_group(name: str) -> str | None:
    m = _DISPOSITIONS_NAME_RE.match(name)
    return m.group(1) if m else None


def _name_tickets(name: str) -> list[int]:
    """The tickets a findings or dispositions file name covers; none when the name is off-pattern."""
    found = findings_name(name)
    group = found[1] if found else _dispositions_group(name)
    return [int(t) for t in group.split("-")] if group else []


@dataclass
class HarvestFacts:
    """What a harvest lists in the review file beside its rows; every harvester adds to one."""

    mappings: Counter = field(default_factory=Counter)
    unmapped: Counter = field(default_factory=Counter)
    skipped: list = field(default_factory=list)
    unharvested: list = field(default_factory=list)

    def tally(self, mapping: Mapping | None, row_mappings: list) -> None:
        """Count a label the harvest rewrote, in the review file and in its row's own list."""
        if mapping:
            (self.unmapped if mapping.to == "unknown" else self.mappings)[mapping] += 1
            row_mappings.append(mapping)


@dataclass
class _RepoHarvest:
    """One cache directory's harvest state, shared by its findings files and its Gemini records:
    the dispositions read in pass 1, the (group, id) pairs a finding has joined, the finding ids
    already harvested, and the review-file facts every harvester adds to."""

    dispositions: dict[str, dict[str, dict]]
    facts: HarvestFacts
    joined: set[tuple[str, str]] = field(default_factory=set)
    seen_finding_ids: set[tuple[str, str]] = field(default_factory=set)


def _split_outcome(fid: str, table: dict[str, dict]) -> Joined:
    """The outcome of a Gemini finding disposed as two ids, `<id>a` and `<id>b`: one ruling that
    divides it. Halves that agree give their outcome; one valued half (fixed, filed, moved) beside
    another readable one gives that one as a partial; anything else, a missing or unreadable half
    included, is unknown. An unreadable half's mapping is the one returned, so its label is listed
    unmapped (the first one only, when both are unreadable)."""
    halves = [(h, table.get(h)) for h in (fid + "a", fid + "b")]
    missing = [h for h, d in halves if d is None]
    if missing:
        return Joined.unknown(
            f"{missing[0]} is missing: a split disposition needs both halves"
        )
    (a_id, a), (b_id, b) = ((h, normalise_outcome(d)) for h, d in halves)
    unread = [(h, j) for h, j in ((a_id, a), (b_id, b)) if j.outcome == "unknown"]
    if unread:
        why = "; ".join(f"{h}: {j.status['reason']}" for h, j in unread)
        return Joined.unknown(
            f"a split half is unreadable ({why})", unread[0][1].mapping
        )
    if a.outcome == b.outcome:
        joined = Joined(a.outcome, a.partial or b.partial, {"status": "known"})
    elif valued := [j for j in (a, b) if j.outcome in VALUE_OUTCOMES]:
        joined = Joined(valued[0].outcome, True, {"status": "known"})
    else:
        return Joined.unknown(
            f"{a_id} and {b_id} are {a.outcome} and {b.outcome}: no one outcome"
        )
    return joined._replace(
        mapping=Mapping(
            "gemini split <id>a + <id>b",
            joined.outcome + ("+partial" if joined.partial else ""),
        )
    )


def _finding_entry(fid, severity, joined: Joined, file, title) -> dict:
    return {
        "id": fid,
        "severity": severity,
        "severity_status": {"status": "known"},
        "outcome": joined.outcome,
        "outcome_status": joined.status,
        "partial": joined.partial,
        "file": file,
        "title": title,
    }
