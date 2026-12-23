#!/usr/bin/env bash
# Re-render a solve guide from its hand-editable source after an edit:
#
#     rerender.sh <work-dir> [--pdf] [-- <solve-guide flags>]
#
# <work-dir> is the guide's directory, ~/.local/share/solve-guide/<slug>
# (never under the cache, which is cleared): its
# guide.json is the source, out/ the step record, and the puzzle input is
# original.scl.txt (a link import) or else rules.json (an image import). Runs
# `kit.sh solve-guide <input> out --max-steps 0 --guide guide.json --grids
# grids`, so the
# record is redrawn and never searched, then copies out/guide.html to the next
# free guide-r<n>.html beside it, counting earlier rounds' .html and .pdf
# files, and prints that path. --pdf also prints the copy to guide-r<n>.pdf
# through print_pdf.py and prints that path.
#
# The grids' pictures live in grids/. On solve-guide's exit 6 (a grid with no
# PNG) each missing id is drawn by render_grids.py under the sudokupad-render
# checkout $SUDOKUPAD_RENDER names (default ~/src/sudokupad-render), from
# original.scl.txt, and solve-guide runs once more. An edit that changes no
# grid draws nothing. grids/drawn-by holds a hash of render_grids.py and
# original.scl.txt; when either changes, the pictures drawn under the old pair
# are removed first, with their .viewbox files and board.json, so every grid is
# drawn again. Flags after `--`
# go to solve-guide as they are: the --time-limit or --proof-limit the record
# was built under, or --image.
#
# Exit codes: the render's own when it fails (2 names what the guide file gets
# wrong, and nothing is copied); 2 when the directory has no guide.json or no
# input, or sits under the cache (the message names the mv that moves it), or
# grids are missing on an image import (no original.scl.txt), with no
# sudokupad-render checkout, or with no ids in solve-guide's listing;
# render_grids.py's when a drawing fails; 6 when grids are still missing after
# drawing them;
# print_pdf.py's when the printout fails; else 0. XDG_CACHE_HOME and
# XDG_DATA_HOME move the two directories (the test uses them).
set -u
here=$(cd "$(dirname "$0")" && pwd)
usage="usage: rerender.sh <work-dir> [--pdf] [-- <solve-guide flags>]"
[ "$#" -ge 1 ] || { echo "$usage" >&2; exit 2; }
dir=$(cd "$1" 2>/dev/null && pwd -P) || { echo "rerender.sh: no directory $1" >&2; exit 2; }
shift
cache=$(realpath -m "${XDG_CACHE_HOME:-$HOME/.cache}/solve-guide")
case $dir/ in
  "$cache"/*)
    data="${XDG_DATA_HOME:-$HOME/.local/share}/solve-guide"
    echo "rerender.sh: $dir is under the cache, which clearing deletes with your edits; move it first: mkdir -p $data && mv $dir $data/" >&2
    exit 2 ;;
esac
pdf=0
if [ "${1:-}" = --pdf ]; then pdf=1; shift; fi
if [ "${1:-}" = -- ]; then shift; elif [ "$#" -gt 0 ]; then echo "$usage" >&2; exit 2; fi

[ -f "$dir/guide.json" ] || { echo "rerender.sh: no guide.json in $dir" >&2; exit 2; }
if [ -f "$dir/original.scl.txt" ]; then input=original.scl.txt
elif [ -f "$dir/rules.json" ]; then input=rules.json
else echo "rerender.sh: $dir has neither original.scl.txt nor rules.json" >&2; exit 2
fi

render=${SUDOKUPAD_RENDER:-$HOME/src/sudokupad-render}
if [ "$input" = original.scl.txt ]; then
  drawn_by=$(cat "$here/render_grids.py" "$dir/original.scl.txt" | sha256sum | cut -c1-16)
  if [ "$(cat "$dir/grids/drawn-by" 2>/dev/null)" != "$drawn_by" ]; then
    rm -f "$dir"/grids/*.png "$dir"/grids/*.viewbox "$dir"/grids/board.json
    mkdir -p "$dir/grids" && echo "$drawn_by" > "$dir/grids/drawn-by"
  fi
fi
guide() {
  # Runs solve-guide and sets the global `missing` to the ids its exit-6
  # listing names, one per line (empty otherwise). Its stdout is captured for
  # that listing and shown on stderr, since this script's stdout is the page
  # path.
  local log rc
  log=$(cd "$dir" && "$here/kit.sh" solve-guide "$input" out --max-steps 0 --guide guide.json --grids grids "$@")
  rc=$?
  [ -n "$log" ] && printf '%s\n' "$log" >&2
  missing=$(printf '%s\n' "$log" | awk '/^missing grid images:$/ { on = 1; next } on && /^  / { print $1 }')
  return "$rc"
}
guide "$@"; rc=$?
if [ "$rc" -eq 6 ]; then
  if [ "$input" != original.scl.txt ]; then
    echo "rerender.sh: SudokuPad draws a guide's grids from the puzzle's original.scl.txt, and an image import has none" >&2
    exit 2
  fi
  if [ ! -d "$render" ]; then
    echo "rerender.sh: no sudokupad-render checkout at $render: set SUDOKUPAD_RENDER to one" >&2
    exit 2
  fi
  if [ -z "$missing" ]; then
    echo "rerender.sh: solve-guide exited 6 but its 'missing grid images:' listing named no ids" >&2
    exit 2
  fi
  # shellcheck disable=SC2086  # one argument per id
  (cd "$dir" && uv run --quiet --project "$render" python "$here/render_grids.py" original.scl.txt grids $missing) >&2 || exit
  guide "$@"; rc=$?
  if [ "$rc" -eq 6 ]; then
    echo "rerender.sh: grids still missing after drawing them: ${missing//$'\n'/ }" >&2
    exit 6
  fi
fi
[ "$rc" -eq 0 ] || exit "$rc"

n=1
for f in "$dir"/guide-r*.html "$dir"/guide-r*.pdf; do
  k=${f##*/guide-r}; k=${k%.*}
  case $k in ''|*[!0-9]*) continue ;; esac
  [ "$k" -ge "$n" ] && n=$((k + 1))
done
page="$dir/guide-r$n.html"
cp "$dir/out/guide.html" "$dir/.guide-r$n.html.partial" && mv "$dir/.guide-r$n.html.partial" "$page" || exit 1
echo "$page"
[ "$pdf" -eq 1 ] || exit 0
python3 "$here/print_pdf.py" "$page" "$dir/guide-r$n.pdf"
