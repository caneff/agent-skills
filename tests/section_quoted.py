"""Quoted pointers: `see "<Heading>" below` or `above` must name a heading of
the file it is in (docs/agents/section-references.md § Quoted pointers)."""

from __future__ import annotations

import re
from bisect import bisect_right
from itertools import accumulate

from section_markdown import code_spans, inside_code_span, paragraphs, prose_lines

# Only "see" makes a quoted phrase a pointer: a quoted label or message
# followed by "below" ('marked "for a PR" below') names no section.
QUOTED = re.compile(
    r"\bsee\s+(?:the\s+)?[\"“]([^\"“”]+)[\"”](?:\s+section)?,?\s+(below|above)\b",
    re.IGNORECASE,
)
QUOTE_MARKER = re.compile(r"^\s*(>\s?)+")


def quoted_pointers(lines: list[str]) -> list[tuple[int, str, str]]:
    """(line number, quoted name, direction) for each pointer outside code.
    Each paragraph is folded to one line, so a pointer may wrap."""
    # Markers come off first, so a bare ">" line ends a quoted paragraph.
    lines = [QUOTE_MARKER.sub("", line) for line in lines]
    found = []
    for index, end in paragraphs(lines, prose_lines(lines)):
        texts = [line.strip() for line in lines[index:end]]
        folded = " ".join(texts)
        starts = [0, *accumulate(len(text) + 1 for text in texts[:-1])]
        spans = code_spans(folded)
        for match in QUOTED.finditer(folded):
            if not inside_code_span(spans, match.start()):
                number = index + bisect_right(starts, match.start())
                found.append((number, match.group(1), match.group(2).lower()))
    return found
