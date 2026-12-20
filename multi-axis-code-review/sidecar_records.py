"""The review sidecars' record format: the findings-<axis>-<n>.jsonl and
dispositions-<n>.jsonl filenames, their line parsers, and the reader that
skips a bad line."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from review_cache import REVIEWS_ROOT

ALL_AXES = ("standards", "spec", "correctness")
AXIS_ALTS = "|".join(ALL_AXES)

# findings-<axis>-<n>.jsonl — one round-1 axis's sidecar.
_FINDING_SIDECAR_RE = re.compile(rf"^findings-({AXIS_ALTS})-(\d+)\.jsonl$")

# dispositions-<n>.jsonl — the worker's sidecar, one per issue (the verification
# pass's, in a legacy sidecar), joining the review's findings across all
# axes by id.
_DISPOSITION_SIDECAR_RE = re.compile(r"^dispositions-(\d+)\.jsonl$")

_VALID_SEVERITIES = {"hard", "judgement"}

# outcome -> the field on that outcome's line that carries its detail
# (the fixing commit sha / the dispute reason / the ticket a finding was
# moved onto). `filed`, `handed-back` and `leftover` are the legacy
# outcomes, still read so their sidecars tally.
OUTCOME_DETAIL_FIELD = {
    "fixed": "sha",
    "disputed": "reason",
    "moved": "ticket",
    "filed": "ticket",
    "handed-back": "command",
    "leftover": "text",
}

# outcome -> the JSON type its detail field must actually be. `filed`'s
# `ticket` is written unquoted (`"ticket": <n>`) per implement/SKILL.md, so
# it and `moved`'s are int; every other detail is prose and must be a non-empty str.
# A str/dict/list slipping through as a "ticket" or a non-str slipping
# through as a `command`/`sha`/`reason` still tallied under Codex's gate
# finding — `str(detail)` on a list or dict "worked" and hid the malformed
# line as if it had parsed cleanly.
_OUTCOME_DETAIL_TYPE = {
    "fixed": str,
    "disputed": str,
    "moved": int,
    "filed": int,
    "handed-back": str,
    "leftover": str,
}


@dataclass(frozen=True)
class Finding:
    id: str
    axis: str
    severity: str  # "hard" | "judgement"
    file: str
    title: str


@dataclass(frozen=True)
class Disposition:
    id: str
    # "fixed" | "disputed" | "moved", or a legacy "filed" | "handed-back" |
    # "leftover"
    outcome: str
    detail: str  # the outcome's field per OUTCOME_DETAIL_FIELD, always as str


def parse_finding_sidecar_filename(filename: str) -> tuple[str, int] | None:
    """Parse one findings-<axis>-<n>.jsonl basename into (axis, issue)."""
    m = _FINDING_SIDECAR_RE.match(filename)
    if not m:
        return None
    return m.group(1), int(m.group(2))


def parse_disposition_sidecar_filename(filename: str) -> int | None:
    """Parse one dispositions-<n>.jsonl basename into its issue number."""
    m = _DISPOSITION_SIDECAR_RE.match(filename)
    if not m:
        return None
    return int(m.group(1))


def parse_finding_line(raw: str) -> Finding | None:
    """Parse one findings-*.jsonl line. Never raises — a malformed or
    incomplete line returns None instead, so a partial write costs one
    line, not the file (the sidecar's whole reason to exist)."""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    fid, axis, severity, file_, title = (
        obj.get("id"),
        obj.get("axis"),
        obj.get("severity"),
        obj.get("file"),
        obj.get("title"),
    )
    if not all(isinstance(v, str) and v for v in (fid, axis, severity, file_, title)):
        return None
    if severity not in _VALID_SEVERITIES:
        return None
    return Finding(id=fid, axis=axis, severity=severity, file=file_, title=title)


def parse_disposition_line(raw: str) -> Disposition | None:
    """Parse one dispositions-*.jsonl line. Never raises, same reason as
    parse_finding_line."""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    fid, outcome = obj.get("id"), obj.get("outcome")
    if not (isinstance(fid, str) and fid) or outcome not in OUTCOME_DETAIL_FIELD:
        return None
    # Severity is checked for presence only, not against _VALID_SEVERITIES: a
    # leftover's severity is the reviewer's own word, and Codex and correctness
    # findings carry `PLAUSIBLE`, `medium` and `low`.
    if outcome == "leftover" and not all(
        isinstance(obj.get(key), str) and obj[key]
        for key in ("file", "title", "severity")
    ):
        return None
    detail = obj.get(OUTCOME_DETAIL_FIELD[outcome])
    expected = _OUTCOME_DETAIL_TYPE[outcome]
    if expected is str:
        if not (isinstance(detail, str) and detail):
            return None
    else:  # int — `filed`'s ticket number
        if not isinstance(detail, int):
            return None
    return Disposition(id=fid, outcome=outcome, detail=str(detail))


def load_jsonl(path: Path, parse_line) -> list:
    """Read a sidecar file line by line, skipping blank lines and any line
    `parse_line` rejects, rather than failing the whole file on one bad
    write. A file truncated mid multibyte character fails decoding before
    any line is even seen — that costs this one file, logged to stderr,
    never the rest of the tally."""
    try:
        text = path.read_text()
    except UnicodeDecodeError as e:
        print(f"warning: skipping undecodable sidecar {path}: {e}", file=sys.stderr)
        return []
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parsed = parse_line(line)
        if parsed is not None:
            out.append(parsed)
    return out


def find_sidecar_files(root: Path = REVIEWS_ROOT) -> list[tuple[str, str]]:
    """(repo_dir, filename) of every findings-*.jsonl or dispositions-*.jsonl exactly one level
    under `root`, skipping any scratch*-prefixed dir (not real reviews). Raises
    FileNotFoundError if `root` doesn't exist, rather than silently reporting zero files."""
    if not root.is_dir():
        raise FileNotFoundError(f"reviews cache not found: {root}")
    out = []
    for pattern in ("findings-*.jsonl", "dispositions-*.jsonl"):
        for path in sorted(root.rglob(pattern)):
            rel_parts = path.relative_to(root).parts
            # the cache layout is exactly root/<repo>/<file>: a stray file in root or a deeper
            # nesting is not a real review bucket
            if len(rel_parts) == 2 and not rel_parts[0].startswith("scratch"):
                out.append((rel_parts[0], path.name))
    return out
