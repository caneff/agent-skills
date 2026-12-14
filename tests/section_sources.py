"""The comments and docstrings check-section-references.py reads (#2597): which
files, their blocks, and where a sentence in one ends."""

from __future__ import annotations

import ast
import io
import re
import tokenize
from bisect import bisect_right
from collections.abc import Callable
from itertools import accumulate
from pathlib import Path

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
DOCSTRING_CLOSE = re.compile(r"""(\"\"\"|'''|["'])$""")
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
            # The string's own source, so a docstring on its "def" line is read
            # alone. Only its closing delimiter comes off: any other quote
            # belongs to the text, such as a quoted name ending a line.
            segment = ast.get_source_segment(text, first.value) or ""
            body = DOCSTRING_CLOSE.sub("", segment).split("\n")
            blocks += numbered_blocks(list(enumerate(body, first.value.lineno)))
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


def fold(block: list[tuple[int, str]]) -> tuple[str, Callable[[int], int]]:
    """A block as one line, and the source line number of an offset in it."""
    folded = " ".join(text for _, text in block)
    starts = [0, *accumulate(len(text) + 1 for _, text in block[:-1])]
    return folded, lambda offset: block[bisect_right(starts, offset) - 1][0]
