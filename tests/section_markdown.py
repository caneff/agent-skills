"""The Markdown block structure check-section-references.py reads: fences,
headings, table rows, paragraphs and code spans."""

from __future__ import annotations

import re
from collections.abc import Iterator
from itertools import accumulate

# A fence closes on its own character, at least as long as the one that
# opened it, with nothing after it: "~~~" inside a longer backtick fence is text.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
BACKTICK_RUN = re.compile(r"`+")
# Paragraph boundaries a code span cannot cross (CommonMark, GFM tables).
# A list item starts a paragraph its continuation lines join; inside a list
# any marker starts the next item, but in other prose only a non-empty bullet
# or an item numbered 1 interrupts, so a wrapped "2. ..." line continues it.
# A paragraph that starts on a marker or indented is read as inside a list.
# Indentation is not measured against a container, so a nested item counts.
LIST_ITEM = re.compile(r"^\s*([-*+]|\d{1,9}[.)])(\s|$)")
LIST_INTERRUPT = re.compile(r"^\s*([-*+]|1[.)])\s+\S")
# A table is a header row followed by this delimiter row, with the same
# number of cells (GFM); a "|" line with no such row under it is ordinary
# paragraph text.
TABLE_DELIMITER = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
QUOTE_MARKER = re.compile(r"^\s*(>\s?)+")


def cell_count(row: str) -> int:
    """GFM cells in a table row: split on unescaped pipes, one leading and
    one trailing pipe being the row's edges rather than separators."""
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return len(UNESCAPED_PIPE.split(row))


def code_spans(text: str) -> list[tuple[int, int]]:
    """(content_start, content_end) for each inline code span in the text (one
    line, or several joined by newlines),
    per the CommonMark rule: a span opens on a backtick run and closes on
    the next run of exactly the same length, not on any lone backtick — so
    `` `§ Build` `` is one span (an outer double-backtick run around a
    single one would leave the single run as plain text)."""
    runs = [(m.start(), m.end()) for m in BACKTICK_RUN.finditer(text)]
    spans = []
    index = 0
    while index < len(runs):
        open_start, open_end = runs[index]
        length = open_end - open_start
        closer = next(
            (
                later
                for later in range(index + 1, len(runs))
                if runs[later][1] - runs[later][0] == length
            ),
            None,
        )
        if closer is None:
            index += 1
            continue
        close_start, _ = runs[closer]
        spans.append((open_end, close_start))
        index = closer + 1
    return spans


def prose_lines(lines: list[str]) -> list[bool]:
    """Per line, False for a fence marker or a line inside a fence."""
    fence = None  # (character, length) of the fence that is open
    prose = []
    for line in lines:
        marker = FENCE.match(line)
        if marker and (
            fence is None
            or (
                marker.group(1)[0] == fence[0]
                and len(marker.group(1)) >= fence[1]
                and not marker.group(2).strip()
            )
        ):
            fence = None if fence else (marker.group(1)[0], len(marker.group(1)))
            prose.append(False)
            continue
        prose.append(fence is None)
    return prose


def standalone_rows(lines: list[str], prose: list[bool]) -> set[int]:
    """Lines no paragraph runs through: fenced lines, and prose lines that
    are a paragraph of their own — a heading, and each row of a table from
    its header down to a blank line, a heading or a fence."""
    rows = {
        index
        for index, line in enumerate(lines)
        if not prose[index] or heading_text(line)
    }
    for index in range(len(lines) - 1):
        below = lines[index + 1]
        if (
            lines[index].strip()
            and "|" in below
            and TABLE_DELIMITER.match(below)
            and cell_count(lines[index]) == cell_count(below)
        ):
            row = index
            while row < len(lines) and lines[row].strip() and row not in rows:
                rows.add(row)
                row += 1
    return rows


def paragraph_end(lines: list[str], index: int, boundary: set[int]) -> int:
    """The index after the last line of the paragraph starting at index: it
    ends at a blank line, a boundary row and the start of a list item
    (LIST_ITEM, LIST_INTERRUPT), and a boundary row is a paragraph alone."""
    if index in boundary:
        return index + 1
    in_list = LIST_ITEM.match(lines[index]) or lines[index][:1].isspace()
    starts_item = LIST_ITEM if in_list else LIST_INTERRUPT
    end = index + 1
    while (
        end < len(lines)
        and lines[end].strip()
        and end not in boundary
        and not starts_item.match(lines[end])
    ):
        end += 1
    return end


def paragraphs(lines: list[str], prose: list[bool]) -> Iterator[tuple[int, int]]:
    """(start, end) line indexes of each paragraph outside fences."""
    boundary = standalone_rows(lines, prose)
    index = 0
    while index < len(lines):
        if not prose[index] or not lines[index].strip():
            index += 1
            continue
        end = paragraph_end(lines, index, boundary)
        yield index, end
        index = end


# A lead-in opens its paragraph, list item or quote in bold: "**Gate mode.**".
BOLD_LEAD = re.compile(r"^\s*(?:(?:[-*+]|\d{1,9}[.)])\s+)?\*\*(.+?)\*\*")


def bold_leads(lines: list[str]) -> list[str]:
    """The text of each bold lead-in outside fences; it may wrap."""
    lines = [QUOTE_MARKER.sub("", line) for line in lines]
    return [
        lead.group(1)
        for start, end in paragraphs(lines, prose_lines(lines))
        if (lead := BOLD_LEAD.match(" ".join(t.strip() for t in lines[start:end])))
    ]


def line_code_spans(lines: list[str]) -> list[list[tuple[int, int]]]:
    """Per line, the code-span content ranges in that line's own offsets. A
    span may cross a line break but not a paragraph boundary
    (paragraph_end), so spans are found over each paragraph's joined text
    and cut back to the lines they cover. A fenced line is code throughout."""
    result: list[list[tuple[int, int]]] = [[] for _ in lines]
    prose = prose_lines(lines)
    for row, is_prose in enumerate(prose):
        if not is_prose:
            result[row].append((0, len(lines[row])))
    for index, end in paragraphs(lines, prose):
        starts = [0, *accumulate(len(line) + 1 for line in lines[index : end - 1])]
        for span_start, span_end in code_spans("\n".join(lines[index:end])):
            for row, line_start in enumerate(starts, index):
                start = max(span_start, line_start) - line_start
                stop = min(span_end, line_start + len(lines[row])) - line_start
                if start < stop:
                    result[row].append((start, stop))
    return result


def inside_code_span(spans: list[tuple[int, int]], position: int) -> bool:
    return any(start <= position < end for start, end in spans)


def heading_text(line: str) -> str | None:
    match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
    return match.group(1).strip() if match else None
