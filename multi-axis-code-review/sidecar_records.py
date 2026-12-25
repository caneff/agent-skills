from __future__ import annotations

import sys
from pathlib import Path

ALL_AXES = ("standards", "spec", "correctness")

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
