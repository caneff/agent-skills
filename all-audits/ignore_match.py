"""The `match` lines of a repo's `.audit-ignore.md`, and the post-filter that
drops the findings they name from a sweep's logs (#2213). The format and what
a line drops: `harness/IGNORE-FILE.md` § `match`. Prose is never interpreted.
"""

import collections
import fnmatch
import json
import re
from pathlib import Path

import findings_log

IGNORE_FILE = ".audit-ignore.md"
LOG_FILE = "findings.jsonl"
DROPPED_FILE = "findings.ignored.jsonl"
# Buckets an audit keeps as non-actionable: their rows are never dropped.
KEPT_BUCKETS = ("keep", "load-bearing")

Match = collections.namedtuple("Match", "audit category glob entry")


def load(repo, audit_names):
    """`(matches, errors)` of `repo`'s ignore file; both empty without one.

    A line that reads as a `match` line but does not parse, or names an audit
    outside `audit_names`, is an error string naming its line number, and no
    `Match`.
    """
    path = Path(repo, IGNORE_FILE)
    if not path.is_file():
        return [], []
    # Any bullet, case or `matches`, with a colon; without one, only when an
    # audit's name follows, so a prose bullet that opens "match ..." is prose.
    names = "|".join(map(re.escape, audit_names))
    looks_like = re.compile(
        rf"\s*(?:[-*+]\s*)?[`*_]*match(?:es)?[`*_]*\s*:|\s*[-*+]\s+match(?:es)?\s+(?:{names})\b",
        re.IGNORECASE,
    )
    matches, errors, entry = [], [], "(no heading)"
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            entry = line.lstrip("#").strip()
            continue
        if not looks_like.match(line):
            continue
        exact = re.fullmatch(r"\s*- match:(.*)", line)
        parts = exact.group(1).split() if exact else []
        if len(parts) not in (2, 3):
            why = "want `- match: <audit> <category> [<path glob>]`"
        elif parts[0] not in audit_names:
            why = f"unknown audit {parts[0]}"
        else:
            glob = parts[2] if len(parts) == 3 else None
            matches.append(Match(parts[0], parts[1], glob, entry))
            continue
        errors.append(f"line {number}: `{line.strip()}` ({why})")
    return matches, errors


def _hit(row, matches):
    """The first of `matches` that drops `row`, or None."""
    if row.get("bucket") in KEPT_BUCKETS:
        return None
    for m in matches:
        if row.get("category") != m.category:
            continue
        if m.glob is None or fnmatch.fnmatchcase(str(row.get("file", "")), m.glob):
            return m
    return None


def apply(collection, audit, matches):
    """Move the rows of `audit`'s findings log under `collection` that
    `matches` name into `DROPPED_FILE` beside it, each as `{"entry", "row"}`;
    returns how many. Every other line stays as it was, a corrupt one included.
    A log nothing is dropped from, or no log, is left untouched.
    """
    mine = [m for m in matches if m.audit == audit]
    log = Path(collection, audit, LOG_FILE)
    if not mine or not log.is_file():
        return 0
    kept, dropped = [], []
    with log.open(encoding="utf-8", errors="surrogateescape", newline="") as f:
        lines = f.read().split("\n")
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        hit = _hit(row, mine) if isinstance(row, dict) else None
        if hit:
            dropped.append({"entry": hit.entry, "row": row})
        else:
            kept.append(line)
    if dropped:
        findings_log.write(str(log.with_name(DROPPED_FILE)), dropped)
        with log.open("w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write("\n".join(kept))
    return len(dropped)


def dropped_count(collection, audit_names):
    """How many rows `apply` moved aside under `collection`, over `audit_names`."""
    paths = (Path(collection, name, DROPPED_FILE) for name in audit_names)
    return sum(len(findings_log.read(p).rows) for p in paths if p.is_file())
