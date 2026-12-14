"""Quoted pointers: `see "<Heading>" below` or `above` must name a heading of
the file it is in (docs/agents/section-references.md § Quoted pointers)."""

from __future__ import annotations

import re
from bisect import bisect_right
from itertools import accumulate

from section_markdown import (
    code_spans,
    inside_code_span,
    paragraph_end,
    prose_lines,
    standalone_rows,
)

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
    prose = prose_lines(lines)
    boundary = standalone_rows(lines, prose)
    found = []
    index = 0
    while index < len(lines):
        if not prose[index] or not lines[index].strip():
            index += 1
            continue
        end = paragraph_end(lines, index, boundary)
        texts = [QUOTE_MARKER.sub("", line).strip() for line in lines[index:end]]
        folded = " ".join(texts)
        starts = [0, *accumulate(len(text) + 1 for text in texts[:-1])]
        spans = code_spans(folded)
        for match in QUOTED.finditer(folded):
            if not inside_code_span(spans, match.start()):
                number = index + bisect_right(starts, match.start())
                found.append((number, match.group(1), match.group(2).lower()))
        index = end
    return found
