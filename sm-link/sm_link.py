"""Inspect, decode and encode SudokuMaker links on sudoku-kit's codec.

Run it under sudoku-kit's environment, which supplies `sudoku_kit` and reads
both payload formats (`D` deflate-raw, `N` lz-string):

    uv run --directory ~/src/sudoku-kit python ~/.agents/skills/sm-link/sm_link.py \
        inspect '<link>' ['<link>' ...]
    ... decode '<link-or-file-or-short-link>' board.json
    ... encode board.json link.txt

`inspect` takes links as arguments or one per line on stdin and prints one line
each; a link that fails is named on stderr and the batch goes on (exit 1).
`decode` and `encode` take `-` for stdin or stdout.
"""

import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

# The app leaves width and height out of a classic 9x9.
DEFAULT_SIZE = 9
COMMANDS = ("inspect", "decode", "encode")
USAGE = (
    "usage: sm_link.py inspect ['<link>' ...] | "
    "decode <source> <destination> | encode <source> <destination>"
)


def _ring_state(cells: Sequence[object], size: int) -> tuple[int, int]:
    """`(filled, total)` for the outer ring, `(0, 0)` when the cells do not
    fill a square board of `size` (the ring would be a fiction)."""
    if size <= 0 or len(cells) != size * size:
        return 0, 0
    ring = [
        index
        for index in range(size * size)
        for row, col in [divmod(index, size)]
        if row in (0, size - 1) or col in (0, size - 1)
    ]
    return sum(1 for index in ring if cells[index]), len(ring)


def _entered(cells: Sequence[object]) -> int:
    """Non-given cells holding a value or a pencil mark."""
    return sum(
        1 for cell in cells if isinstance(cell, dict) and cell and not cell.get("given")
    )


def _size(puzzle: dict, cell_count: int) -> int:
    """Board edge: `width`, else 9 for a classic 9x9 the app left bare, else
    the square root of the cell count when the cells say another size."""
    width = puzzle.get("width")
    if isinstance(width, int):
        return width
    root = math.isqrt(cell_count)
    if cell_count and root * root == cell_count:
        return root
    return DEFAULT_SIZE


def inspect_document(doc: dict) -> str:
    """One report line for a decoded puzzle document."""
    puzzle = doc.get("puzzle")
    if not isinstance(puzzle, dict):
        raise ValueError("the document has no puzzle block")
    cells = puzzle.get("cells") or []
    constraints = puzzle.get("constraints") or []
    size = _size(puzzle, len(cells))
    givens = sum(1 for cell in cells if isinstance(cell, dict) and cell.get("given"))
    types = sorted(
        {c.get("type") for c in constraints if isinstance(c, dict)},
        key=lambda t: (t is None, str(t)),
    )
    segments = [
        f"{size}x{size}",
        f"{len(cells)} cells",
        f"{givens} given{'' if givens == 1 else 's'}",
    ]
    ring_filled, ring_total = _ring_state(cells, size)
    if ring_total:
        segments.append(f"ring: {ring_filled}/{ring_total}")
    segments.append(f"entered: {_entered(cells)}")
    segments.append("types {" + ",".join(str(t) for t in types) + "}")
    return " · ".join(segments)


def _write(destination: str, text: str, stdout: TextIO) -> None:
    if destination == "-":
        stdout.write(text)
    else:
        Path(destination).write_text(text, encoding="utf-8")


def _inspect(
    links: list[str], stdin: TextIO, stdout: TextIO, stderr: TextIO, codec
) -> int:
    links = links or [line.strip() for line in stdin if line.strip()]
    if not links:
        print(USAGE, file=stderr)
        return 2
    failed = False
    for link in links:
        try:
            print(inspect_document(codec.read_puzzle(link)), file=stdout)
        except (OSError, ValueError) as exc:
            failed = True
            print(f"error: {link[:60]}: {exc}", file=stderr)
    return 1 if failed else 0


def _decode(source: str, destination: str, stdout: TextIO, codec) -> None:
    text = json.dumps(codec.read_puzzle(source), indent=2) + "\n"
    _write(destination, text, stdout)


def _encode(
    source: str, destination: str, stdin: TextIO, stdout: TextIO, codec
) -> None:
    raw = stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    _write(destination, codec.encode_link(json.loads(raw)) + "\n", stdout)


def main(
    argv: Sequence[str],
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    codec=None,
) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(USAGE, file=stderr)
        return 2
    if codec is None:
        from sudoku_kit import link_codec as codec
    command, args = argv[0], list(argv[1:])
    if command == "inspect":
        return _inspect(args, stdin, stdout, stderr, codec)
    if len(args) != 2:
        print(USAGE, file=stderr)
        return 2
    try:
        if command == "decode":
            _decode(args[0], args[1], stdout, codec)
        else:
            _encode(args[0], args[1], stdin, stdout, codec)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], sys.stdin, sys.stdout, sys.stderr))
