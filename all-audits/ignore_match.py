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
from audits_data import KEPT_BUCKETS

IGNORE_FILE = ".audit-ignore.md"
DROPPED_FILE = "findings.ignored.jsonl"

# CommonMark: a fence opens on a run of 3+ backticks or tildes at up to three
# spaces of indent and closes only on the same character, a run at least as
# long, and no text after it (`implement-spec/body_grammar.py` is the same rule).
_FENCE_OPEN = re.compile(r" {0,3}(`{3,}|~{3,})")
_FENCE_CLOSE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*$")

Match = collections.namedtuple("Match", "audit category glob entry")
Ignore = collections.namedtuple("Ignore", "matches errors")


def load(repo, audit_names):
    """The `Ignore` of `repo`'s ignore file; both lists empty without one.

    A line that reads as a `match` line but does not parse, names an audit
    outside `audit_names`, or sits inside a code fence is an error string
    naming its line number, and no `Match`.
    """
    path = Path(repo, IGNORE_FILE)
    if not path.is_file():
        return Ignore([], [])
    # Any list or quote marker, case or `matches`, with a colon; without one,
    # only when an audit's name follows, so a prose bullet that opens
    # "match ..." is prose.
    names = "|".join(map(re.escape, audit_names))
    marker = r"(?:[-*+]|\d+[.)])"
    looks_like = re.compile(
        rf"[\s>]*(?:{marker}\s*)?[`*_]*match(?:es)?[`*_]*\s*:"
        rf"|[\s>]*{marker}\s+match(?:es)?\s+(?:{names})\b",
        re.IGNORECASE,
    )
    matches, errors, entry, fence = [], [], "(no heading)", None
    text = path.read_text(encoding="utf-8", errors="replace")
    for number, line in enumerate(text.splitlines(), 1):
        if fence is None:
            mark = _FENCE_OPEN.match(line)
            if mark:
                fence = mark.group(1)  # an opener may carry an info string
                continue
        else:
            mark = _FENCE_CLOSE.match(line)  # a closer may not
            if (
                mark
                and mark.group(1)[0] == fence[0]
                and len(mark.group(1)) >= len(fence)
            ):
                fence = None
                continue
        if line.startswith("#") and not fence:
            entry = line.lstrip("#").strip()
            continue
        if not looks_like.match(line):
            continue
        exact = re.fullmatch(r"\s*- match:(.*)", line)
        parts = exact.group(1).split() if exact else []
        if fence:
            why = "inside a code fence"
        elif len(parts) not in (2, 3):
            why = "want `- match: <audit> <category> [<path glob>]`"
        elif parts[0] not in audit_names:
            why = f"unknown audit {parts[0]}"
        else:
            glob = parts[2] if len(parts) == 3 else None
            matches.append(Match(parts[0], parts[1], glob, entry))
            continue
        errors.append(f"line {number}: `{line.strip()}` ({why})")
    return Ignore(matches, errors)


def _hit(row, matches):
    """The first of `matches` that drops `row`, or None."""
    bucket = str(row.get("bucket", "")).lower()
    for m in matches:
        if bucket in KEPT_BUCKETS.get(m.audit, ()):
            continue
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
    log = Path(collection, audit, findings_log.LOG_FILE)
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


def dropped_count(collection, audit):
    """How many rows `apply` moved aside from `audit`'s log under `collection`."""
    path = Path(collection, audit, DROPPED_FILE)
    return len(findings_log.read(path).rows) if path.is_file() else 0
