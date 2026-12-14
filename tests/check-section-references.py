#!/usr/bin/env python3
"""Verify section references point at headings that still exist, from Markdown
and from comments and docstrings in Python, shell, Rust and JavaScript.

The grammar this enforces is written down in docs/agents/section-references.md.
"""

from __future__ import annotations

import ast
import io
import os
import re
import subprocess
import sys
import tokenize
from bisect import bisect_right
from itertools import accumulate, pairwise
from pathlib import Path

ROOT = Path(
    os.environ.get("SECTION_REFERENCES_ROOT", Path(__file__).resolve().parent.parent)
).resolve()
PATH = re.compile(r"(?<![\w.-])([~\w./-]+\.md)\b")
# A reference is a section sign, whitespace, then a name that runs to the line
# end, another section sign, or a backtick (the close of a code span). A sign
# written "\\§" is the word, not a reference, and is never read.
SECTION = re.compile(r"(?<!\\)§\s+(\d+|[A-Za-z][^§`\n]*)")
TRAILING_PUNCTUATION = ".,;:!?)]}"
# "§ The merge step 3 ..." points at the section "The merge" and its third
# numbered step; whatever follows the locator is prose, not part of the name.
# "§ Before the PR: step 6" is the same pointer with a colon. The name may
# hold no punctuation, so a sentence break cannot join two clauses into one.
# The non-empty name and the mandatory whitespace before "step" are joint
# guards on a heading that is itself "Step 3: ...": either one alone keeps
# the locator from matching there, so relax both at once and every
# "§ Step N" label becomes "", which matches_heading accepts against any
# heading at all. Such a heading keeps only "Step 3" as its label
# (HEADING_STEP), so prose after it cannot leak into the name.
# The locator takes "step"/"steps", any case, a number or a spelled-out one
# to ten, and an optional range ("steps 3-5"); every number named must be a
# "<n>." or "<n>)" list item, or a "Step <n>" sub-heading, in the target
# section (section_has_steps).
# Known limits: a spelled-out number above ten is not recognised; a second
# locator in the same pointer ("step 3 and step 9") is not read; lazily
# numbered lists ("1." on every item) do not satisfy the check.
NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
        1,
    )
}
STEP_NUMBER = rf"(\d+|{'|'.join(NUMBER_WORDS)})"
STEP_LOCATOR = re.compile(
    rf"^([^.,;:!?)}}\]]+?):?\s+steps?\s+{STEP_NUMBER}(?:\s*[-\u2013\u2014]\s*{STEP_NUMBER})?\b",
    re.IGNORECASE,
)
# A fence closes on its own character, at least as long as the one that
# opened it, with nothing after it: "~~~" inside a longer backtick fence is text.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
LOOSE_STEP_LOCATOR = re.compile(
    STEP_LOCATOR.pattern.replace("[^.,;:!?)}\\]]+?", ".+?"), re.IGNORECASE
)
HEADING_STEP = re.compile(r"^(step\s+\d+)\b", re.IGNORECASE)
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


def line_code_spans(lines: list[str]) -> list[list[tuple[int, int]]]:
    """Per line, the code-span content ranges in that line's own offsets. A
    span may cross a line break but not a paragraph boundary
    (paragraph_end), so spans are found over each paragraph's joined text
    and cut back to the lines they cover. A fenced line is code throughout."""
    result: list[list[tuple[int, int]]] = [[] for _ in lines]
    prose = prose_lines(lines)
    boundary = standalone_rows(lines, prose)
    index = 0
    while index < len(lines):
        if not prose[index]:
            result[index].append((0, len(lines[index])))
            index += 1
            continue
        if not lines[index].strip():
            index += 1
            continue
        end = paragraph_end(lines, index, boundary)
        starts = [0, *accumulate(len(line) + 1 for line in lines[index : end - 1])]
        for span_start, span_end in code_spans("\n".join(lines[index:end])):
            for row, line_start in enumerate(starts, index):
                start = max(span_start, line_start) - line_start
                stop = min(span_end, line_start + len(lines[row])) - line_start
                if start < stop:
                    result[row].append((start, stop))
        index = end
    return result


def inside_code_span(spans: list[tuple[int, int]], position: int) -> bool:
    return any(start <= position < end for start, end in spans)


# Dated records never read as a source of references (#1970); still valid targets.
# Why they are exempt: docs/agents/section-references.md.
EXEMPT_SOURCES = ("docs/agents/friction-log.md", "docs/agents/ablations.md")


def tracked_files(*patterns: str) -> list[Path]:
    output = subprocess.check_output(
        ["git", "ls-files", "--", *patterns], cwd=ROOT, text=True
    )
    return [
        ROOT / name
        for name in output.splitlines()
        if not name.startswith(("docs/research/", "tests/fixtures/"))
    ]


def heading_text(line: str) -> str | None:
    match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
    return match.group(1).strip() if match else None


def sections(path: Path) -> list[tuple[str, str]]:
    """Each heading with its text, down to the next heading of its level or
    higher. Fenced code is not a heading and not part of the text."""
    lines = path.read_text().splitlines()
    prose = prose_lines(lines)
    starts = []  # (line index, level, heading text)
    for index, line in enumerate(lines):
        if prose[index] and (heading := heading_text(line)):
            starts.append((index, len(line) - len(line.lstrip("#")), heading))
    found = []
    for position, (index, level, heading) in enumerate(starts):
        end = next(
            (later for later, deeper, _ in starts[position + 1 :] if deeper <= level),
            len(lines),
        )
        body = [lines[i] for i in range(index + 1, end) if prose[i]]
        found.append((heading, "\n".join(body)))
    return found


def section_has_steps(body: str, steps: list[int]) -> bool:
    return all(
        re.search(rf"(?mi)^(?:\s*{n}[.)]\s|#{{1,6}}\s+step\s+{n}\b)", body)
        for n in steps
    )


def resolve(path_text: str, source: Path, tracked: set[Path]) -> Path | None:
    if path_text.startswith("~/.agents/skills/"):
        candidate = ROOT / path_text.removeprefix("~/.agents/skills/")
        return candidate if candidate in tracked else None
    candidate = Path(path_text)
    if candidate.is_absolute():
        return candidate if candidate in tracked else None
    for base in (source.parent, ROOT):
        resolved = (base / candidate).resolve()
        if resolved in tracked:
            return resolved
    return None


def step_number(text: str) -> int:
    return int(text) if text.isdigit() else NUMBER_WORDS[text.lower()]


def located_steps(locator: re.Match[str]) -> list[int]:
    first = step_number(locator.group(2))
    last = step_number(locator.group(3)) if locator.group(3) else first
    # A descending range is a typo; name both ends so the check can fail.
    return list(range(first, last + 1)) if last >= first else [first, last]


# Pinned by tests/section_reference_trimmers_test.py. PROSE_TRIMMERS run in
# order before the step-locator reading, which needs the label's own
# punctuation ("Before the PR: step 5") intact; add a new one here and it runs.
# PUNCTUATION_TRIMMER is separate and runs last, feeding only the final reading.
PROSE_TRIMMERS = (
    ("cross-reference conjunction", lambda v: v.split(" and §", 1)[0]),
    ("trailing conjunction", lambda v: re.sub(r"\s+and\s*$", "", v)),
    ("possessive", lambda v: v.split("'s", 1)[0]),
)
# The one set of marks that end a name; the comma reading below tests the
# same first mark the trimmer cuts at.
CUT_MARK = re.compile(r"[.,;:!?)}\]]")
PUNCTUATION_TRIMMER = (
    "sentence punctuation",
    lambda v: CUT_MARK.split(v, maxsplit=1)[0].strip(),
)


class CommaCut(str):
    """A label the name's first sentence punctuation cut at a comma. It matches
    a heading only up to that heading's own first comma (matches_heading), so
    a reference left on a renamed heading cannot pass as a bare prefix."""


def reference_targets(match: re.Match[str]) -> list[tuple[str, list[int]]]:
    """The (section name, step numbers) readings of a pointer, best first.

    The first reads the name up to the step locator whatever punctuation it
    holds, which is right for a heading like "Build: deployment"; the last
    stops the name at the first punctuation mark, which is right when prose
    follows ("§ Alpha. Then step 2 matters"). The caller takes the first
    reading that names a heading.

    A name cut at a comma (the first mark is a comma, or a locator follows a
    comma: "§ Answer, step 2") comes back as a CommaCut. A name that starts
    with "Step <n>" is exempt: its label is the heading's own "Step <n>"
    and stays a prefix, so "§ Step 3, then prose" meets "Step 3: Plan"."""
    value = match.group(1).strip()
    if value.isdigit():
        return [(value, [])]
    for _, trim in PROSE_TRIMMERS:
        value = trim(value)
    readings = []
    for pattern in (LOOSE_STEP_LOCATOR, STEP_LOCATOR):
        locator = pattern.match(value)
        if locator:
            label = locator.group(1).strip()
            if label.endswith(","):
                label = CommaCut(label.rstrip(", "))
            readings.append((label, located_steps(locator)))
    cut = CUT_MARK.search(value)
    comma_cut = cut is not None and cut.group() == ","
    value = PUNCTUATION_TRIMMER[1](value)
    heading_step = HEADING_STEP.match(value)
    label = heading_step.group(1) if heading_step else value
    readings.append((CommaCut(label) if comma_cut and not heading_step else label, []))
    return readings


def normalize(text: str) -> str:
    return " ".join(text.rstrip(TRAILING_PUNCTUATION).split())


def matches_heading(label: str, heading: str) -> bool:
    if label.isdigit():
        return heading.startswith(f"{label}.")
    if isinstance(label, CommaCut):
        return normalize(heading.split(",", 1)[0]) == normalize(label)
    return normalize(heading).startswith(normalize(label))


def resolve_heading(
    label: str, candidates: list[tuple[str, str]]
) -> tuple[list[str], list[str]]:
    """(bodies, ambiguous headings) for the label among (heading, body) pairs
    that already pass matches_heading. An exact normalized match wins over
    any number of prefix matches — a step that only exists in a sibling
    heading sharing the name's prefix must not be read as if it were in the
    named heading (#990). With no exact match, a single prefix match is the
    answer; more than one is ambiguous and neither is returned as a body.
    A duplicated exact match (two headings that normalize the same) is the
    same ambiguity by another route and is refused the same way, rather than
    reading "any of them holds the step" — that read is #990's own escape,
    reopened inside this branch."""
    matches = [
        (heading, body)
        for heading, body in candidates
        if matches_heading(label, heading)
    ]
    if not matches:
        return [], []
    if not label.isdigit():
        exact = [
            (heading, body)
            for heading, body in matches
            if normalize(heading) == normalize(label)
        ]
        if len(exact) == 1:
            return [exact[0][1]], []
        if len(exact) > 1:
            return [], [heading for heading, _ in exact]
    if len(matches) == 1:
        return [matches[0][1]], []
    return [], [heading for heading, _ in matches]


def check_pointer(
    pointer: re.Match[str],
    cut_at_backtick: bool,
    inside_span: bool,
    readings: list[tuple[str, list[int]]],
    target: Path,
    headings: dict[Path, list[tuple[str, str]]],
) -> str | None:
    """What is wrong with one pointer at `target`, or None if it resolves."""
    # The name stops at a backtick. That is the close of a code
    # span only when the sign sits inside one; anywhere else it is
    # inline code in the name, and cutting there would let a prefix
    # of the heading match after the code part is renamed.
    # A name is "cut" at the backtick only when nothing but
    # ordinary sentence punctuation (PUNCTUATION_TRIMMER) sits
    # between it and the backtick: that punctuation already ends
    # the reference on its own, so a code span right after it is
    # unrelated prose, not part of the name — same as a step
    # locator matching first, which legitimately ends the name at
    # its own boundary well before the backtick ("step 3's Gemini
    # pass ... `.scratch/`" reads as step 3, the rest is prose).
    # A prose trimmer (possessive, conjunction) does not count as
    # ending it — applying that first, ahead of this guard, is
    # what let "Build's `release`" and "Build and `release`" read
    # as the already-shortened name "Build" and skip the guard
    # (#1005).
    raw_name = pointer.group(1).strip()
    has_step_locator = len(readings) > 1
    if (
        cut_at_backtick
        and not inside_span
        and not has_step_locator
        and PUNCTUATION_TRIMMER[1](raw_name) == raw_name
    ):
        return (
            f"§ {raw_name} is cut at inline code: inline code in a heading "
            "name is unsupported, write the plain heading"
        )

    ambiguous: list[str] = []
    # The loop's last reading is used after it: `break` keeps the one that matched.
    for label, steps in readings:  # noqa: B007
        candidates, ambiguous = resolve_heading(label, headings[target])
        if candidates or ambiguous:
            break
    where = target.relative_to(ROOT)
    if ambiguous:
        return f"§ {label} is ambiguous in {where}: matches {', '.join(ambiguous)}"
    if not candidates:
        return f"§ {label} not found in {where}"
    if steps != sorted(steps):
        return f"§ {label} steps {steps} run backwards"
    if not any(section_has_steps(body, steps) for body in candidates):
        return f"§ {label} steps {steps} not all numbered items in {where}"
    return None


# Comments and docstrings (#2597). Each block of them is folded to one line, so
# a pointer wrapped across a line break is read; only a pointer whose sentence
# names a Markdown file is checked.
SOURCE_SUFFIXES = (".py", ".sh", ".rs", ".js", ".mjs")
COMMENT_LINE = {
    ".sh": re.compile(r"^\s*#+!?(.*)$"),
    ".rs": re.compile(r"^\s*//[/!]?(.*)$"),
}
COMMENT_LINE[".js"] = COMMENT_LINE[".mjs"] = COMMENT_LINE[".rs"]
# The stop of "e.g.", "i.e.", "vs." and "cf." ends no sentence.
SENTENCE_END = re.compile(
    r"(?<=[.!?])(?<![a-z]\.[a-z]\.)(?<!\bvs\.)(?<!\bcf\.)\s+(?=[A-Z`(\[])"
)
# "<sign> Build of target.md": the file named after the section.
POSTFIX_PATH = re.compile(r"\s+of\s+`?([~\w./-]+\.md)\b")


def numbered_blocks(
    numbered: list[tuple[int, str]], starts: frozenset[int] = frozenset()
) -> list[list[tuple[int, str]]]:
    """Runs of consecutive (line number, text) with text in them: a gap in the
    numbers or an empty text ends a block, and a number in `starts` begins one."""
    blocks: list[list[tuple[int, str]]] = []
    previous = None
    for number, text in numbered:
        text = text.strip()
        if not text:
            previous = None
            continue
        if previous != number - 1 or number in starts:
            blocks.append([])
        blocks[-1].append((number, text))
        previous = number
    return blocks


def python_blocks(text: str) -> list[list[tuple[int, str]]]:
    """Comment and docstring blocks. Raises SyntaxError or TokenError on a file
    that does not parse, so it is never read as holding no pointer."""
    comments: list[tuple[int, str]] = []
    trailing: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type != tokenize.COMMENT:
            continue
        comments.append((token.start[0], token.string.lstrip("#!").strip()))
        if token.line[: token.start[1]].strip():
            trailing.add(token.start[0])
    # A trailing comment starts a block, which the lines under it may continue.
    blocks = numbered_blocks(comments, frozenset(trailing))
    lines = text.splitlines()
    for node in ast.walk(ast.parse(text)):
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        first = node.body[0] if node.body else None
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            numbered = [
                (number, lines[number - 1].strip().strip("\"'"))
                for number in range(first.lineno, first.end_lineno + 1)
            ]
            blocks += numbered_blocks(numbered)
    return blocks


def line_comment_blocks(text: str, suffix: str) -> list[list[tuple[int, str]]]:
    """Blocks of whole-line comments in shell, Rust or JavaScript. A "#" line
    in a heredoc body is read too: telling one from a quoted "<<" takes a shell parser, and a
    wrong skip would drop the rest of the file with nothing red."""
    return numbered_blocks(
        [
            (number, comment.group(1))
            for number, line in enumerate(text.splitlines(), 1)
            if (comment := COMMENT_LINE[suffix].match(line))
        ]
    )


def block_failures(
    block: list[tuple[int, str]],
    source: Path,
    tracked: set[Path],
    headings: dict[Path, list[tuple[str, str]]],
) -> list[str]:
    folded = " ".join(text for _, text in block)
    starts = [0, *accumulate(len(text) + 1 for _, text in block[:-1])]
    spans = code_spans(folded)
    failures = []
    edges = [0, *(m.end() for m in SENTENCE_END.finditer(folded)), len(folded)]
    for begin, end in pairwise(edges):
        for found in SECTION.finditer(folded, begin, end):
            before = [
                m.group(1)
                for m in PATH.finditer(folded, begin, found.start())
                if not m.group(1).startswith("//")  # the tail of a URL
            ]
            # "of <file>.md" names the target only right after the name, with no
            # punctuation between, and no file named ahead of the sign.
            postfix = POSTFIX_PATH.search(found.group(0))
            if (
                postfix
                and not before
                and not CUT_MARK.search(found.group(0), 0, postfix.start())
            ):
                named = postfix.group(1)
                pointer = SECTION.match(found.group(0)[: postfix.start()])
            else:
                named = before[-1] if before else None
                pointer = found
            if named is None or pointer is None:
                continue
            number = block[bisect_right(starts, found.start()) - 1][0]
            readings = reference_targets(pointer)
            target = resolve(named, source, tracked)
            if target is None:
                problem = (
                    f"§ {readings[-1][0]} names {named}, which is no tracked "
                    "Markdown file"
                )
            else:
                stop = found.start() + len(pointer.group(0))
                problem = check_pointer(
                    pointer,
                    folded[stop : stop + 1] == "`",
                    inside_code_span(spans, found.start()),
                    readings,
                    target,
                    headings,
                )
            if problem:
                failures.append(f"{source.relative_to(ROOT)}:{number}: {problem}")
    return failures


def source_kind(path: Path) -> str | None:
    """The suffix whose comment rules read this file, or None. A script with no
    suffix is read by what its shebang names."""
    if path.suffix:
        return path.suffix if path.suffix in SOURCE_SUFFIXES else None
    with path.open("rb") as handle:
        first = handle.readline()
    if not first.startswith(b"#!"):
        return None
    for name, kind in ((b"python", ".py"), (b"node", ".js"), (b"sh", ".sh")):
        if name in first:
            return kind
    return None


def source_failures(
    tracked: set[Path], headings: dict[Path, list[tuple[str, str]]]
) -> list[str]:
    failures: list[str] = []
    for source in tracked_files():
        if not source.is_file() or (kind := source_kind(source)) is None:
            continue
        source = source.resolve()
        text = source.read_text()
        if kind == ".py":
            try:
                blocks = python_blocks(text)
            except (SyntaxError, tokenize.TokenError) as error:
                failures.append(f"{source.relative_to(ROOT)}: does not parse: {error}")
                continue
        else:
            blocks = line_comment_blocks(text, kind)
        for block in blocks:
            failures += block_failures(block, source, tracked, headings)
    return failures


def main() -> int:
    files = tracked_files("*.md")
    tracked = {path.resolve() for path in files}
    headings = {path.resolve(): sections(path) for path in files}
    failures: list[str] = []

    for source in files:
        if source.relative_to(ROOT).as_posix() in EXEMPT_SOURCES:
            continue
        source = source.resolve()
        latest_named_file: Path | None = None
        previous_line_named_file: Path | None = None
        lines = source.read_text().splitlines()
        spans_by_line = line_code_spans(lines)
        for number, line in enumerate(lines, 1):
            for pointer in SECTION.finditer(line):
                # Bound once: every reading pointer offers, step-locator ones
                # first, the plain fallback last (reference_targets' own
                # order). Reused below instead of re-parsed per use, so
                # "a step locator matched" is this list holding more than the
                # one fallback entry, not a fact re-derived from scratch.
                readings = reference_targets(pointer)
                named = [
                    resolve(path.group(1), source, tracked)
                    for path in PATH.finditer(line)
                ]
                target = next((path for path in reversed(named) if path), None)
                if "this file" in line:
                    target = source
                if target is None and "of that file" in line[pointer.start() :]:
                    target = latest_named_file
                if target is None:
                    if previous_line_named_file not in (None, source):
                        failures.append(
                            f"{source.relative_to(ROOT)}:{number}: bare § {readings[-1][0]} "
                            f"follows {previous_line_named_file.relative_to(ROOT)}"
                        )
                        continue
                    target = source

                problem = check_pointer(
                    pointer,
                    line[pointer.end() : pointer.end() + 1] == "`",
                    inside_code_span(spans_by_line[number - 1], pointer.start()),
                    readings,
                    target,
                    headings,
                )
                if problem:
                    failures.append(f"{source.relative_to(ROOT)}:{number}: {problem}")

            named_on_line = [
                resolve(path.group(1), source, tracked) for path in PATH.finditer(line)
            ]
            previous_line_named_file = next(
                (path for path in reversed(named_on_line) if path), None
            )
            latest_named_file = previous_line_named_file or latest_named_file

    failures += source_failures(tracked, headings)
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
