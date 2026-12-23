"""Draw a solve guide's missing grids through sudokupad-render's state mode:

    render_grids.py <puzzle.scl.txt> <grids dir> <id>...

Runs under sudokupad-render's project (`uv run --project`), which `rerender.sh`
does. `<grids dir>/grids.json` holds the requests `solve-guide --grids` wrote,
each `{"id", "actions", "cosmetics"}` (sudoku-kit's `guide_grids`). For each id
named, the puzzle plus that request's cosmetics is saved as
`<grids dir>/<id>.scl.txt` and drawn with its actions to `<grids dir>/<id>.png`,
all in one `screenshot` launch with SudokuPad's cell grid kept; grids drawn
before come from sudokupad-render's own cache. The launch also writes each
board's viewBox to `<grids dir>/<id>.viewbox` (`x y w h`, 64 units per cell),
and `<grids dir>/board.json` holds `{"top", "left", "cellSize"}`: the regions'
corner on the sheet and the puzzle's stated cell size (`null` when it states
none), so a caller can place marks over a grid's PNG.

A request counts cells as the rules file does: the square the puzzle's regions
cover starts at r1c1 (sudoku-kit's `sudokupad_import`). SudokuPad counts the
whole sheet, so on a puzzle drawn inside a ring of outside cells every `sl:`
cell, line point and overlay centre moves by the regions' top-left corner. An
arrow line (one with `headLength`, in cells) gets its head from
`cosmetics.add_line`; overlays are SudokuPad's own fields and go in as they are.

Exit codes: 0 drawn; 1 a render failed (the message names the output, or every
id of the launch when the renderer names none, and the renderer's reason; that
PNG is not written); 2 an id is not in grids.json.
"""

import copy
import json
import re
import sys
from pathlib import Path

from sudokupad_render import codec, cosmetics
from sudokupad_render.render_real import RenderError, screenshot

SELECT = re.compile(r"sl:r(\d+)c(\d+)")


def corner(puzzle):
    """(top, left): where the regions' square starts on the sheet; (0, 0) with no regions."""
    cells = [cell for region in puzzle.get("regions") or [] for cell in region]
    if not cells:
        return 0, 0
    return min(r for r, _ in cells), min(c for _, c in cells)


def _action(action, top, left):
    m = SELECT.fullmatch(action)
    if not m:
        return action
    return f"sl:r{int(m[1]) + top}c{int(m[2]) + left}"


def _point(point, top, left):
    return [point[0] + top, point[1] + left]


def grid_puzzle(puzzle, request):
    """(puzzle with the request's cosmetics, actions), both moved onto the sheet."""
    top, left = corner(puzzle)
    puzzle = copy.deepcopy(puzzle)
    for line in request["cosmetics"]["lines"]:
        head = {"head_length": line["headLength"]} if "headLength" in line else {}
        cosmetics.add_line(
            puzzle,
            [_point(p, top, left) for p in line["wayPoints"]],
            color=line["color"],
            thickness=line["thickness"],
            arrowhead="headLength" in line,
            **head,
        )
    for overlay in request["cosmetics"]["overlays"]:
        moved = {**overlay, "center": _point(overlay["center"], top, left)}
        puzzle.setdefault("overlays", []).append(moved)
    return puzzle, [_action(a, top, left) for a in request["actions"]]


def main(argv):
    if len(argv) < 3:
        print(
            "usage: render_grids.py <puzzle.scl.txt> <grids dir> <id>...",
            file=sys.stderr,
        )
        return 2
    source, grids, ids = argv[0], Path(argv[1]), argv[2:]
    requests = {r["id"]: r for r in json.loads((grids / "grids.json").read_text())}
    unknown = [i for i in ids if i not in requests]
    if unknown:
        print(
            f"render_grids.py: not in {grids / 'grids.json'}: {', '.join(unknown)}",
            file=sys.stderr,
        )
        return 2
    puzzle = codec.load(source)
    shots = []
    for grid_id in ids:
        marked, actions = grid_puzzle(puzzle, requests[grid_id])
        scl = cosmetics.save_scl(marked, grids / f"{grid_id}.scl.txt")
        shots.append((scl, grids / f"{grid_id}.png", actions))
    top, left = corner(puzzle)
    board = {"top": top, "left": left, "cellSize": puzzle.get("cellSize")}
    (grids / "board.json").write_text(json.dumps(board) + "\n")
    try:
        screenshot(shots, grid=True, viewbox=True)
    except RenderError as e:
        where = e.png or f"the launch drawing {' '.join(ids)}"
        print(f"render_grids.py: {where}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
