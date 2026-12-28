"""Draw a solve guide's missing grids through sudokupad-render:

    render_grids.py <puzzle.scl.txt> <grids dir> <id>...

Runs under sudokupad-render's project (`uv run --project`), which `rerender.sh` does.
`<grids dir>/grids.json` holds the requests `solve-guide --grids` wrote, each `{"id",
"actions", "cosmetics"}` (sudoku-kit's `guide_grids`), the last two empty: a request is
for the bare board. Per id named, one launch writes `<grids dir>/<id>.scl.txt` (the
puzzle), `<id>.png` and `<id>.viewbox` (`x y w h`, 64 units per cell). `<grids dir>/board.json` holds `{"top",
"left", "cellSize"}`: the regions' corner on the sheet and the puzzle's stated cell size
(`null` when it states none), so a caller can place marks over a grid's PNG.

Exit codes: 0 drawn; 1 a render failed (the message names the output, or every id of the
launch when the renderer names none; that PNG is not written); 2 an id is not in
grids.json, or its request has actions or cosmetics.
"""

import json
import sys
from pathlib import Path

from sudokupad_render import codec
from sudokupad_render.render_real import RenderError, screenshot


def corner(puzzle):
    """(top, left): where the regions' square starts on the sheet; (0, 0) with no regions."""
    cells = [cell for region in puzzle.get("regions") or [] for cell in region]
    if not cells:
        return 0, 0
    return min(r for r, _ in cells), min(c for _, c in cells)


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
    marked = [
        i
        for i in ids
        if requests[i].get("actions") or any(requests[i].get("cosmetics", {}).values())
    ]
    if marked:
        print(
            f"render_grids.py: only a bare board is drawn; actions or cosmetics in: {', '.join(marked)}",
            file=sys.stderr,
        )
        return 2
    puzzle = codec.load(source)
    shots = []
    for grid_id in ids:
        scl = grids / f"{grid_id}.scl.txt"
        scl.write_text(codec.dump_scl(puzzle))
        shots.append((scl, grids / f"{grid_id}.png"))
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
