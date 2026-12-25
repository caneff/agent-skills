from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ALL_AXES = ("standards", "spec", "correctness")
AXIS_ALTS = "|".join(ALL_AXES)

_FINDING_SIDECAR_RE = re.compile(rf"^findings-({AXIS_ALTS})-(\d+)\.jsonl$")

_DISPOSITION_SIDECAR_RE = re.compile(r"^dispositions-(\d+)\.jsonl$")

_VALID_SEVERITIES = {"hard", "judgement"}

# outcome -> the field carrying its detail (fixing sha / dispute reason / ticket moved onto).
# `filed`, `handed-back` and `leftover` are legacy outcomes, still read so their sidecars tally.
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
    severity: str
    file: str
    title: str


@dataclass(frozen=True)
class Disposition:
    id: str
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
    """Parse one findings-*.jsonl line. Never raises: a malformed or incomplete line
    returns None, so a partial write costs one line, not the file."""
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
    """Parse one dispositions-*.jsonl line. Never raises, for the reason
    `parse_finding_line` gives."""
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
    else:
        if not isinstance(detail, int):
            return None
    return Disposition(id=fid, outcome=outcome, detail=str(detail))


def load_jsonl(path: Path, parse_line) -> list:
    """Read a sidecar line by line, skipping blank lines and any line `parse_line` rejects.
    A file truncated mid multibyte character fails decoding whole: that costs this one file,
    logged to stderr, never the rest of the tally."""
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


def find_sidecar_files(root: Path) -> list[tuple[str, str]]:
    """(repo_dir, filename) of every findings-*.jsonl or dispositions-*.jsonl one level
    under `root`, skipping scratch*-prefixed dirs (not real reviews). A missing `root`
    raises FileNotFoundError, never zero files."""
    if not root.is_dir():
        raise FileNotFoundError(f"reviews cache not found: {root}")
    out = []
    for pattern in ("findings-*.jsonl", "dispositions-*.jsonl"):
        for path in sorted(root.rglob(pattern)):
            rel_parts = path.relative_to(root).parts
            if len(rel_parts) == 2 and not rel_parts[0].startswith("scratch"):
                out.append((rel_parts[0], path.name))
    return out
