#!/usr/bin/env python3
"""Verify section references point at headings that still exist, from Markdown
and from comments and docstrings in Python, shell, Rust and JavaScript.

The grammar this enforces is written down in docs/agents/section-references.md.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tokenize
from functools import cache
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from section_markdown import (
    bold_leads,
    code_spans,
    heading_text,
    inside_code_span,
    line_code_spans,
    prose_lines,
)
from section_quoted import named_pointers, quoted_pointers
from section_sources import (
    POSTFIX_PATH,
    SENTENCE_END,
    fold,
    line_comment_blocks,
    python_blocks,
    source_kind,
)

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
# numbered step; what follows the locator is prose. "§ Before the PR: step 6"
# is the same pointer with a colon. The name may hold no punctuation, so a
# sentence break cannot join two clauses into one.
# The non-empty name and the mandatory whitespace before "step" are joint
# guards on a heading that is itself "Step 3: ...": relax both at once and
# every "§ Step N" label becomes "", which matches_heading accepts against any
# heading at all.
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
LOOSE_STEP_LOCATOR = re.compile(
    STEP_LOCATOR.pattern.replace("[^.,;:!?)}\\]]+?", ".+?"), re.IGNORECASE
)
HEADING_STEP = re.compile(r"^(step\s+\d+)\b", re.IGNORECASE)
# Dated records: never read as a source of references, still valid targets.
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


def sections(path: Path) -> list[tuple[str, str]]:
    """Each heading with its text, down to the next heading of its level or
    higher. Fenced code is not a heading and not part of the text."""
    lines = path.read_text().splitlines()
    prose = prose_lines(lines)
    starts = []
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


# PROSE_TRIMMERS run in order before the step-locator reading, which needs the
# label's own punctuation ("Before the PR: step 5") intact. PUNCTUATION_TRIMMER
# runs last and feeds only the final reading.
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
    """The (section name, step numbers) readings of a pointer, best first; the
    caller takes the first that names a heading.

    The first reads the name up to the step locator whatever punctuation it
    holds (right for "Build: deployment"); the last stops at the first
    punctuation mark (right when prose follows: "§ Alpha. Then step 2 matters").

    A name cut at a comma comes back as a CommaCut, unless it starts with
    "Step <n>": that label is the heading's own, so "§ Step 3, then prose"
    meets "Step 3: Plan"."""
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
    # A label of nothing but punctuation would be a prefix of every heading.
    name = normalize(label)
    return bool(name) and normalize(heading).startswith(name)


def resolve_heading(
    label: str, candidates: list[tuple[str, str]]
) -> tuple[list[str], list[str]]:
    """(bodies, ambiguous headings) for the label among (heading, body) pairs. An
    exact normalized match wins over any number of prefix matches: a step that
    exists only in a sibling heading sharing the prefix must not be read as in
    the named heading. With no exact match one prefix match is the answer; more
    than one, or a duplicated exact match, is ambiguous and returns no body."""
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
    # A backtick closes a code span only when the sign sits inside one; anywhere
    # else it is inline code in the name, and cutting there would let a prefix of
    # the heading match after the code part is renamed. Sentence punctuation or a
    # step locator before the backtick already ends the name, so those pass. A
    # prose trimmer (possessive, conjunction) does not end it: trimming first let
    # "Build's `release`" read as "Build" and skip this guard.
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


@cache
def lead_ins(path: Path) -> list[str]:
    return bold_leads(path.read_text().splitlines())


# <file>.md "<Heading>" in a comment or docstring.
def quoted_failures(
    block: list[tuple[int, str]],
    source: Path,
    tracked: set[Path],
    headings: dict[Path, list[tuple[str, str]]],
) -> list[str]:
    failures = []
    for number, named, name in named_pointers(block, PATH):
        target = resolve(named, source, tracked)
        if target is None:
            problem = f'"{name}" names {named}, which is no tracked Markdown file'
        else:
            names = [heading for heading, _ in headings[target]]
            names += lead_ins(target)
            if any(matches_heading(name, heading) for heading in names):
                continue
            problem = f'{named} "{name}": no such heading or bold lead-in'
        failures.append(f"{source.relative_to(ROOT)}:{number}: {problem}")
    return failures


# Each comment or docstring block is folded to one line, so a pointer wrapped
# across a line break is read; only a pointer whose sentence names a Markdown
# file is checked.
def block_failures(
    block: list[tuple[int, str]],
    source: Path,
    tracked: set[Path],
    headings: dict[Path, list[tuple[str, str]]],
) -> list[str]:
    folded, line_of = fold(block)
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
            number = line_of(found.start())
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
            failures += quoted_failures(block, source, tracked, headings)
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
                # Step-locator readings first, the plain fallback last: more than one entry
                # means a step locator matched.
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

        for number, name, direction in quoted_pointers(lines):
            if not any(matches_heading(name, h) for h, _ in headings[source]):
                failures.append(
                    f'{source.relative_to(ROOT)}:{number}: see "{name}" {direction}: '
                    "no such heading in this file"
                )

    failures += source_failures(tracked, headings)
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
