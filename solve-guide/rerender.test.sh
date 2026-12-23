#!/usr/bin/env bash
# rerender.sh at its command line, through the real kit.sh: a stand-in
# sudoku-kit checkout (no dependencies, so no network) and a fake
# `solve-guide` on PATH that records its arguments and writes out/guide.html.
# Each run copies the page to the next free guide-r<n>.html; a refused guide
# file passes its exit status through and copies nothing; --pdf prints the
# copy through print_pdf.py (a fake shot-scraper writes the PDF).
# Grids: when the work directory holds requests.json, the fake solve-guide
# answers as the real one does with --grids: it writes grids/grids.json and
# exits 6 listing each id with no grids/<id>.png. A stand-in sudokupad-render
# checkout (its package on PYTHONPATH) logs each screenshot() launch and
# writes the PNGs, so the tests see which grids were drawn, from what puzzle
# and actions, and that a wording-only edit draws none.
# Blind to: the library's own checks and drawing, sudokupad-render's own
# cosmetics and SudokuPad itself, and Chrome.
set -u
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
fail=0

kit="$tmp/kit"
mkdir -p "$kit/src/sudoku_kit" "$tmp/bin"
touch "$kit/src/sudoku_kit/guide_file.py"
printf '[project]\nname = "stand-in"\nversion = "0"\nrequires-python = ">=3.10"\ndependencies = []\n' > "$kit/pyproject.toml"
cat > "$tmp/bin/solve-guide" <<'EOF'
#!/bin/sh
echo "$@" > args.txt
echo "$@" >> calls.txt
[ -f refuse ] && { echo "guide file: entry 2 skips step 9" >&2; exit 2; }
if [ -f requests.json ]; then
  mkdir -p grids && cp requests.json grids/grids.json
  missing=$(python3 -c 'import json, os
for r in json.load(open("requests.json")):
    if not os.path.isfile("grids/" + r["id"] + ".png"): print(r["id"])')
  if [ -n "$missing" ]; then
    echo "missing grid images:"; for i in $missing; do echo "  $i"; done
    exit 6
  fi
fi
mkdir -p out && echo "<html>page $(cat guide.json)</html>" > out/guide.html
EOF
render="$tmp/render"
mkdir -p "$render/src/sudokupad_render"
printf '[project]\nname = "stand-in-render"\nversion = "0"\nrequires-python = ">=3.10"\ndependencies = []\n\n[tool.uv]\npackage = false\n' > "$render/pyproject.toml"
touch "$render/src/sudokupad_render/__init__.py"
cat > "$render/src/sudokupad_render/codec.py" <<'PY'
import json
def load(src):
    text = open(src).read().strip()
    assert text.startswith("scl"), src
    return json.loads(text[3:])
def dump_scl(puzzle):
    return "scl" + json.dumps(puzzle, sort_keys=True)
PY
cat > "$render/src/sudokupad_render/cosmetics.py" <<'PY'
from pathlib import Path
from sudokupad_render import codec
def add_line(puzzle, way_points, *, color, thickness, arrowhead=False, head_length=0.3):
    puzzle.setdefault("lines", []).append({"wayPoints": [list(p) for p in way_points], "color": color,
        "thickness": thickness, "arrowhead": arrowhead, "head_length": head_length})
def save_scl(puzzle, path):
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(codec.dump_scl(puzzle))
    return out
PY
cat > "$render/src/sudokupad_render/render_real.py" <<'PY'
import json, os
from pathlib import Path
class RenderError(Exception):
    def __init__(self, png, reason):
        super().__init__(reason)
        self.png = png
def screenshot(shots, *, grid=False, viewbox=False):
    shots = [(str(s), str(p), list(a)) for s, p, a in shots]
    with open(os.environ["FAKE_RENDER_LOG"], "a") as f:
        f.write(json.dumps({"grid": grid, "viewbox": viewbox, "shots": shots}) + "\n")
    if os.environ.get("FAKE_RENDER_FAIL"):
        raise RenderError(Path(shots[0][1]), "action vl:x rejected")
    if os.environ.get("FAKE_RENDER_NOTHING"):
        return
    for src, png, _ in shots:
        Path(png).write_bytes(b"\x89PNG" + Path(src).read_bytes())
PY
cat > "$tmp/bin/shot-scraper" <<'EOF'
#!/bin/sh
while [ "$#" -gt 0 ]; do [ "$1" = -o ] && printf '%%PDF-1.4 fake' > "$2"; shift; done
EOF
chmod +x "$tmp/bin/solve-guide" "$tmp/bin/shot-scraper"
log="$tmp/launches.jsonl"
touch "$log"
run() { PATH="$tmp/bin:$PATH" SUDOKU_KIT="$kit" SUDOKUPAD_RENDER="$render" PYTHONPATH="$render/src" \
  FAKE_RENDER_LOG="$log" bash "$here/rerender.sh" "$@" 2>&1; }

w="$tmp/link-puzzle"
mkdir -p "$w/out"
echo v1 > "$w/guide.json"; touch "$w/original.scl.txt" "$w/rules.json"
out=$(run "$w"); rc=$?
if [ "$rc" -ne 0 ] || [ "$out" != "$w/guide-r1.html" ] || [ "$(cat "$w/guide-r1.html")" != "<html>page v1</html>" ]; then
  echo "FAIL: first run did not copy the page to guide-r1.html (rc=$rc): $out"; fail=1
fi
if [ "$(cat "$w/args.txt")" != "original.scl.txt out --max-steps 0 --guide guide.json --grids grids" ]; then
  echo "FAIL: a link import did not render from original.scl.txt without searching: $(cat "$w/args.txt")"; fail=1
fi

echo v2 > "$w/guide.json"; touch "$w/guide-r5.html"
out=$(run "$w" -- --time-limit 60); rc=$?
if [ "$rc" -ne 0 ] || [ "$out" != "$w/guide-r6.html" ] || [ "$(cat "$w/guide-r6.html")" != "<html>page v2</html>" ]; then
  echo "FAIL: a later run did not take the next free number after guide-r5.html (rc=$rc): $out"; fail=1
fi
if [ "$(cat "$w/args.txt")" != "original.scl.txt out --max-steps 0 --guide guide.json --grids grids --time-limit 60" ]; then
  echo "FAIL: flags after -- were not passed on: $(cat "$w/args.txt")"; fail=1
fi

i="$tmp/image-puzzle"
mkdir -p "$i"
echo v1 > "$i/guide.json"; touch "$i/rules.json"
out=$(run "$i"); rc=$?
if [ "$rc" -ne 0 ] || [ "$(cat "$i/args.txt")" != "rules.json out --max-steps 0 --guide guide.json --grids grids" ]; then
  echo "FAIL: an image import did not render from rules.json (rc=$rc): $out"; fail=1
fi

touch "$i/refuse"
out=$(run "$i"); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"skips step 9"* ]] || [ -e "$i/guide-r2.html" ]; then
  echo "FAIL: a refused guide file did not pass exit 2 through, or a page was copied (rc=$rc): $out"; fail=1
fi
rm "$i/refuse"

out=$(run "$i" --pdf); rc=$?
if [ "$rc" -ne 0 ] || [ ! -f "$i/guide-r2.html" ] || [ "$(head -c 5 "$i/guide-r2.pdf" 2>/dev/null)" != "%PDF-" ] \
   || [ "$out" != "$i/guide-r2.html"$'\n'"$i/guide-r2.pdf" ]; then
  echo "FAIL: --pdf did not print guide-r2.pdf beside guide-r2.html (rc=$rc): $out"; fail=1
fi

p="$tmp/pdf-rounds"
mkdir -p "$p"; echo v1 > "$p/guide.json"; touch "$p/original.scl.txt" "$p/guide-r3.pdf"
out=$(run "$p"); rc=$?
if [ "$rc" -ne 0 ] || [ "$out" != "$p/guide-r4.html" ]; then
  echo "FAIL: a run after guide-r3.pdf did not take guide-r4.html (rc=$rc): $out"; fail=1
fi

e="$tmp/empty"
mkdir -p "$e"; touch "$e/original.scl.txt"
out=$(run "$e"); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"no guide.json"* ]]; then
  echo "FAIL: a work directory without guide.json was not refused (rc=$rc): $out"; fail=1
fi

n="$tmp/no-input"
mkdir -p "$n"; echo v1 > "$n/guide.json"
out=$(run "$n"); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"original.scl.txt"* ]] || [[ "$out" != *"rules.json"* ]]; then
  echo "FAIL: a work directory without an input was not refused naming both (rc=$rc): $out"; fail=1
fi

c="$tmp/cache/solve-guide/000OLD"
mkdir -p "$c"; echo v1 > "$c/guide.json"; touch "$c/original.scl.txt"
out=$(XDG_CACHE_HOME="$tmp/cache" XDG_DATA_HOME="$tmp/data" run "$c"); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"mv $c $tmp/data/solve-guide/"* ]] || [ -e "$c/guide-r1.html" ]; then
  echo "FAIL: a work directory under the cache was not refused with the mv to the data directory (rc=$rc): $out"; fail=1
fi
ln -s "$tmp/cache/solve-guide" "$tmp/guides"
for via in "$c" "$tmp/guides/000OLD"; do
  out=$(XDG_CACHE_HOME="$tmp/cache/" XDG_DATA_HOME="$tmp/data" run "$via"); rc=$?
  if [ "$rc" -ne 2 ] || [[ "$out" != *"under the cache"* ]]; then
    echo "FAIL: $via (trailing-slash XDG_CACHE_HOME, or a symlinked path) was not refused as under the cache (rc=$rc): $out"; fail=1
  fi
done
out=$(XDG_CACHE_HOME="$tmp/cache" XDG_DATA_HOME="$tmp/data" run "$w"); rc=$?
if [ "$rc" -ne 0 ]; then
  echo "FAIL: a work directory outside the cache was refused (rc=$rc): $out"; fail=1
fi

# Grids. The puzzle's sheet has a ring of outside cells: its regions start at
# sheet row 1, column 1, so the rules file's r1c1 is SudokuPad's r2c2.
launches() { wc -l < "$log"; }
g="$tmp/grids-puzzle"
mkdir -p "$g"; echo v1 > "$g/guide.json"
printf 'scl{"regions": [[[1, 1], [1, 2]], [[2, 1], [2, 2]]], "cells": []}' > "$g/original.scl.txt"
cat > "$g/requests.json" <<'JSON'
[{"id": "aaaa", "actions": ["sl:r1c1", "vl:5", "ds"],
  "cosmetics": {"lines": [{"wayPoints": [[0.5, 0.5], [1.5, 0.5]], "color": "#d0342c", "thickness": 4, "headLength": 0.3}],
                "overlays": [{"center": [0.5, 1.5], "width": 0.9, "height": 0.9, "rounded": true,
                              "backgroundColor": "#00000000", "borderColor": "#d0342c"}]}},
 {"id": "bbbb", "actions": ["sl:r2c1", "co:q", "ds"], "cosmetics": {"lines": [], "overlays": []}}]
JSON
out=$(run "$g"); rc=$?
if [ "$rc" -ne 0 ] || [ "${out##*$'\n'}" != "$g/guide-r1.html" ] || [ "$(wc -l < "$g/calls.txt")" -ne 2 ] || [ "$(launches)" -ne 1 ]; then
  echo "FAIL: missing grids were not drawn in one launch and the guide run again (rc=$rc, launches=$(launches)): $out"; fail=1
fi
problems=$(python3 - "$log" "$g/grids" <<'PY'
import json, sys
launch = json.loads(open(sys.argv[1]).read().splitlines()[0])
grids = sys.argv[2]
def scl(name):
    return json.loads(open(f"{grids}/{name}.scl.txt").read()[3:])
want_shots = [["grids/aaaa.scl.txt", "grids/aaaa.png", ["sl:r2c2", "vl:5", "ds"]],
              ["grids/bbbb.scl.txt", "grids/bbbb.png", ["sl:r3c2", "co:q", "ds"]]]
if launch["shots"] != want_shots:
    print("shots (sources, pngs, actions shifted onto the sheet):", launch["shots"])
if launch["grid"] is not True:
    print("the launch hid SudokuPad's cell grid")
if launch["viewbox"] is not True:
    print("the launch did not ask for each board's viewBox")
board = json.load(open(f"{grids}/board.json"))
if board != {"top": 1, "left": 1, "cellSize": None}:
    print("board.json is not the regions' corner with no stated cell size:", board)
a = scl("aaaa")
if a.get("regions") != [[[1, 1], [1, 2]], [[2, 1], [2, 2]]]:
    print("the per-grid puzzle lost the original's fields:", a)
if a.get("lines") != [{"wayPoints": [[1.5, 1.5], [2.5, 1.5]], "color": "#d0342c", "thickness": 4,
                       "arrowhead": True, "head_length": 0.3}]:
    print("the arrow was not added as a shifted line with an arrowhead:", a.get("lines"))
if a.get("overlays") != [{"center": [1.5, 2.5], "width": 0.9, "height": 0.9, "rounded": True,
                          "backgroundColor": "#00000000", "borderColor": "#d0342c"}]:
    print("the circle was not added as a shifted overlay:", a.get("overlays"))
if "lines" in scl("bbbb") or "overlays" in scl("bbbb"):
    print("a grid with no cosmetics gained some:", scl("bbbb"))
PY
) || problems="$problems (the check script crashed)"
if [ -n "$problems" ]; then echo "FAIL: grid requests were not drawn as asked: $problems"; fail=1; fi

echo v2 > "$g/guide.json"; rm "$g/calls.txt"
out=$(run "$g"); rc=$?
if [ "$rc" -ne 0 ] || [ "$(cat "$g/guide-r2.html")" != "<html>page v2</html>" ] || [ "$(launches)" -ne 1 ] \
   || [ "$(wc -l < "$g/calls.txt")" -ne 1 ]; then
  echo "FAIL: a wording-only edit launched a render or ran the guide twice (rc=$rc, launches=$(launches)): $out"; fail=1
fi

sed -i 's/"bbbb"/"cccc"/' "$g/requests.json"
out=$(run "$g"); rc=$?
drawn=$(tail -n 1 "$log" | python3 -c 'import json, sys; print(" ".join(s[1].rsplit("/", 1)[1] for s in json.load(sys.stdin)["shots"]))')
if [ "$rc" -ne 0 ] || [ "$(launches)" -ne 2 ] || [ "$drawn" != "cccc.png" ] || [ ! -f "$g/guide-r3.html" ]; then
  echo "FAIL: a step change did not draw only the changed grid (rc=$rc, launches=$(launches), drawn=$drawn): $out"; fail=1
fi

sed -i 's/"cccc"/"dddd"/' "$g/requests.json"
out=$(FAKE_RENDER_FAIL=1 run "$g"); rc=$?
if [ "$rc" -ne 1 ] || [[ "$out" != *"dddd.png"* ]] || [[ "$out" != *"action vl:x rejected"* ]] || [ -e "$g/guide-r4.html" ]; then
  echo "FAIL: a failed render did not stop naming the grid and the action, or a page was copied (rc=$rc): $out"; fail=1
fi
out=$(FAKE_RENDER_NOTHING=1 run "$g"); rc=$?
if [ "$rc" -ne 6 ] || [[ "$out" != *"still missing"* ]] || [ -e "$g/guide-r4.html" ]; then
  echo "FAIL: grids still missing after the render did not exit 6, or a page was copied (rc=$rc): $out"; fail=1
fi

out=$(cd "$g" && PYTHONPATH="$render/src" FAKE_RENDER_LOG="$log" python3 "$here/render_grids.py" original.scl.txt grids zzzz 2>&1); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *zzzz* ]]; then
  echo "FAIL: render_grids.py did not refuse an id grids.json lacks (rc=$rc): $out"; fail=1
fi

printf 'scl{"regions": [[[0, 0]]], "cells": [], "cellSize": 50}' > "$g/original.scl.txt"
touch "$g/grids/old.viewbox"; echo stale > "$g/grids/board.json"
before=$(launches)
out=$(run "$g"); rc=$?
if [ -e "$g/grids/old.viewbox" ] || [ "$(tr -d ' \n' < "$g/grids/board.json")" != '{"top":0,"left":0,"cellSize":50}' ]; then
  echo "FAIL: a changed original.scl.txt left an old .viewbox, or board.json is not the new corner and stated cell size: $(cat "$g/grids/board.json")"; fail=1
fi
drawn=$(tail -n 1 "$log" | python3 -c 'import json, sys; print(" ".join(s[1].rsplit("/", 1)[1] for s in json.load(sys.stdin)["shots"]))')
if [ "$rc" -ne 0 ] || [ "$(launches)" -ne $((before + 1)) ] || [ "$drawn" != "aaaa.png dddd.png" ]; then
  echo "FAIL: a changed original.scl.txt did not draw every grid again (rc=$rc, drawn=$drawn): $out"; fail=1
fi

e6="$tmp/unlisted"
mkdir -p "$e6/bin"; echo v1 > "$e6/guide.json"; cp "$g/original.scl.txt" "$e6/"
printf '#!/bin/sh\necho "missing grid images:"\nexit 6\n' > "$e6/bin/solve-guide"; chmod +x "$e6/bin/solve-guide"
mkdir -p "$e6/grids"; touch "$e6/grids/x.viewbox" "$e6/grids/x.png"; echo stale > "$e6/grids/board.json"
before=$(launches)
out=$(PATH="$e6/bin:$tmp/bin:$PATH" SUDOKU_KIT="$kit" SUDOKUPAD_RENDER="$render" PYTHONPATH="$render/src" FAKE_RENDER_LOG="$log" bash "$here/rerender.sh" "$e6" 2>&1); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"named no ids"* ]] || [ "$(launches)" -ne "$before" ]; then
  echo "FAIL: an exit 6 listing no ids was not refused before drawing (rc=$rc): $out"; fail=1
fi
if [ -e "$e6/grids/x.viewbox" ] || [ -e "$e6/grids/x.png" ] || [ -e "$e6/grids/board.json" ]; then
  echo "FAIL: a new puzzle or script left an old PNG, .viewbox or board.json in grids/ when nothing was drawn"; fail=1
fi

m="$tmp/image-grids"
mkdir -p "$m"; echo v1 > "$m/guide.json"; touch "$m/rules.json"; cp "$g/requests.json" "$m/"
before=$(launches)
out=$(run "$m"); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"original.scl.txt"* ]] || [ "$(launches)" -ne "$before" ] || [ -e "$m/guide-r1.html" ]; then
  echo "FAIL: an image import's missing grids were not refused naming original.scl.txt (rc=$rc): $out"; fail=1
fi

sed -i 's/"dddd"/"eeee"/' "$g/requests.json"
out=$(PATH="$tmp/bin:$PATH" SUDOKU_KIT="$kit" SUDOKUPAD_RENDER="$tmp/no-render" FAKE_RENDER_LOG="$log" bash "$here/rerender.sh" "$g" 2>&1); rc=$?
if [ "$rc" -ne 2 ] || [[ "$out" != *"$tmp/no-render"* ]] || [[ "$out" != *SUDOKUPAD_RENDER* ]]; then
  echo "FAIL: a missing sudokupad-render checkout was not refused naming SUDOKUPAD_RENDER (rc=$rc): $out"; fail=1
fi

[ "$fail" -eq 0 ] && echo "ok: rerender.sh renders from guide.json to the next guide-r<n>.html, draws only missing grids through sudokupad-render, passes refusals through, refuses a cache directory, and prints a PDF on --pdf"
exit "$fail"
