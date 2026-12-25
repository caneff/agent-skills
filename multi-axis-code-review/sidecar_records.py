"""The review sidecars' shared constants, the reader that skips a bad line, and
the finder of the sidecar files in the review cache."""

from __future__ import annotations

import sys
from pathlib import Path

ALL_AXES = ("standards", "spec", "correctness")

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


def find_sidecar_files(root: Path) -> list[tuple[str, str]]:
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
