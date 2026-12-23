---
name: solve-guide
description: Turn one of Chris's puzzles (a SudokuPad link, or an image plus its rules text) into a short solve guide page whose grids SudokuPad draws; an image import is checked and searched, but gets a page only from a SudokuPad puzzle.
disable-model-invocation: true
---

# Solve guide

`/solve-guide <SudokuPad link | image path> [rules text]`

sudoku-kit's command line does every proof: it imports the puzzle, checks it,
searches for steps and draws the guide. You write the words. A grid in the
guide never shows a step the command line did not prove, and the guide file
you write must cover its step record exactly (the Refusals section of
`$SUDOKU_KIT/docs/guide-file.md`), so every key idea names steps of the
record.

**A guide is a solution path.** It lives only under the work directory below
(and a printout's destination), outside every repo; it is never committed,
attached, pasted into a ticket or PR, or published (the Solution paths
section of sudoku-kit's `AGENTS.md`). `print_pdf.py` refuses a destination
inside a git work tree.

## Setup

Every command runs through `kit.sh`, which points `uv run` at the sudoku-kit
checkout `$SUDOKU_KIT` names (default `~/src/sudoku-kit`) and refuses one
without the guide library. Until sudoku-kit#127 reaches main, export
`SUDOKU_KIT` as a checkout of `origin/spec-127`. Pick a slug (the Logic
Masters id, such as `000XYZ`, else the title in kebab case) and work in its
directory:

```
export SUDOKU_KIT=~/src/sudoku-kit
mkdir -p ~/.local/share/solve-guide/<slug> ~/.cache/solve-guide/<slug>
cd ~/.local/share/solve-guide/<slug>
```

The work directory is `~/.local/share/solve-guide/<slug>`, never `~/.cache`:
Chris hand-edits the guide there (§ 8), and anything that clears the cache
would delete his edits. It holds the input, `out/`, `guide.json` and the
rendered copies. The check screenshots below are throwaway and go to
`~/.cache/solve-guide/<slug>/`.

**A guide an earlier version left at `~/.cache/solve-guide/<slug>`** moves
instead of the first `mkdir` above (the `mv` creates the directory, and into
one that exists it nests), with its edits and renders:
`mkdir -p ~/.local/share/solve-guide && mv ~/.cache/solve-guide/<slug> ~/.local/share/solve-guide/`.
`rerender.sh` refuses a directory still under the cache and prints that line.

`K=~/.agents/skills/solve-guide/kit.sh` below. Each command line call names
the puzzle input and `out` as its output directory; `out/steps.json`, the step
record, carries across calls, so every later call resumes from it. Every call
re-runs the checks and re-proves the record, so a `--time-limit` or
`--proof-limit` raised on one call is carried on every later call, the
render's included. The exit codes are `solve_guide.py`'s docstring's; the
sections below say what to do on each.

## 1. Import

- **A SudokuPad link.** Write it to `link.txt` with your file-write tool, never
  into a shell string. create-lmd-page's renderer draws SudokuPad's own
  picture of it, the original the checks compare against, and saves the
  puzzle's encoded string beside it as `original.scl.txt`. That file is the
  input: the command line reads a `.txt` file as an encoded string, never a
  link. SudokuPad also draws every grid of the guide from it (§ 7). Then run
  the checks without searching:

  ```
  uv run --project ~/src/sudokupad-render --with pillow python ~/.agents/skills/create-lmd-page/board_png.py "$(cat link.txt)" original.png
  $K solve-guide original.scl.txt out --max-steps 0 --image original.png
  ```

  The input from here on is `original.scl.txt`. Exit 2 that names an item the
  importer does not read (a rule type it does not recognise) means you write
  the rules file yourself, as for an image: dump the puzzle JSON with
  `$K python -c 'import json, sys; from sudoku_kit import sudokupad_codec as c; json.dump(c.read_puzzle(sys.argv[1]), sys.stdout, indent=1)' original.scl.txt > puzzle.json`
  and translate it. Any other exit 2 message is the input's fault: report it
  and stop.
- **An image plus rules text.** Read the image, then write `rules.json` by
  hand in the format `$SUDOKU_KIT/src/sudoku_kit/rules_file.py`'s docstring
  defines, each clue's `rule` a key of `clue_rules.RULES` with the cell and
  value conventions that module's docstring gives. Put the rules text
  verbatim in `rules_text`. Then:

  ```
  $K solve-guide rules.json out --max-steps 0 --image <image path>
  ```

  The input from here on is `rules.json`. It has no `original.scl.txt`, so
  SudokuPad cannot draw its grids: the checks and the search run, and § 7's
  render refuses (exit 2) until the guide has a SudokuPad puzzle to draw on.

A rule that no key of `clue_rules.RULES` expresses cannot be checked or
searched: stop and tell Chris which rule, so the library can gain it. A
`rules.json` you write is the input to every later call.

`--image` belongs to the import checks only: it puts the original beside the
render the checks compare. The search and the render run without it, so the
guide opens on SudokuPad's starting grid. Pass `--image` to them only
when Chris asks for the original beside the guide.

## 2. Checks

The command prints `unique:` and `solution fits:`.

- Exit 1: the puzzle is not unique, or the stored solution breaks a clue (it
  names which). Report it and stop: a guide needs a unique puzzle.
- Exit 5: the uniqueness check hit `--time-limit`. Offer a rerun with a higher
  `--time-limit`; nothing is searched until one gives a verdict.
- Exit 0: `out/render.html` holds the plain render beside the original.
  Screenshot it
  (`shot-scraper out/render.html -o ~/.cache/solve-guide/<slug>/render-check.png
  --silent`), open the image and compare the two clue by clue: every dot,
  line, cage and given in the original is in the render, and nothing else
  is. A difference goes back
  into the rules file you wrote, or to Chris when it is the importer's, and
  the checks run again.

**Image input stops here for Chris.** Open `out/render.html` for him in his
personal Chrome (`flow/claude/VISUAL-INSPECTION.md` § Showing me a file), say
what you compared, and end the turn asking him to approve the side-by-side.
The search starts only on his approval. A link's import is checked against
SudokuPad's own drawing, so it goes on to the search without asking.

## 3. Search

One background job on one core, so the turn ends while it runs:

```
job-run --name solve-guide-<slug> --timeout 0 -- ~/.agents/skills/solve-guide/kit.sh solve-guide <input> out
```

Launch it with `run_in_background` and end the turn; its completion wakes you.
It prints `search: <outcome> after <n> steps (<h> hard)`. Exit 0 is solved
(go to § 5 Read). Exit 3 is stuck: § 4. Exit 5 has two causes, told apart by
the message:

- `search: timeout` and `proofs hit --proof-limit`: the search found no step
  but some proof ran out of time. `out/steps.json` holds that stuck point.
  Offer Chris a rerun with a higher `--proof-limit`, and treat it as stuck
  (§ 4) until then.
- No `search:` line (a check or re-proving the record timed out): nothing was
  written. Run again with the limits the record was built under, raised if
  the message names one.

## 4. Stuck

Do § 5 to § 7 on the record as it stands: a partial guide. The library ends
the page with "The search is stuck here" over the stuck-point grid and its
candidates; a record with no steps takes an empty `entries` list, so that grid
is the whole guide. Open it for Chris (§ 7), say which cells are still open, and
offer the hint loop:

1. Chris gives a hint in chat ("r3c4 is 5 because of the black dot and box 2").
2. Translate it into a claim as the step record writes one, cells counted from
   0 (`{"cell": [2, 3], "digits": [5]}`, the cell's remaining digits), and the
   constraints it uses, each by its name in `rules.json` (`row 5`,
   `region 2`, a clue's `id`) or as `solve-deductions` prints it (`box 5`,
   `black dot at r12c12`): copy the names straight from § 5's lines. A
   printed name that stands for two clues (a corner dot) names both.
3. Run it as the search job of § 3, adding
   `--hint '<claim JSON>' --named '<name>'` (one `--named` per constraint).
   Exit 2 naming a constraint: that name is neither in `rules.json` nor one
   `solve-deductions` prints; fix it. Exit
   4: the hint was not proved; report the `witness:` line it prints (a
   filling that keeps the constraints and breaks the claim) and ask again.
   Otherwise the hint is appended as a step and the search goes on from it:
   back to § 3's outcomes.

A step whose `by` is `hint` in `out/steps.json` came from Chris; the guide
credits him for it.

## 5. Read

```
$K solve-deductions out
```

prints the step record grouped into deductions, one line each:
`D<k> (steps <numbers>): <claims>, from <constraints>.` Each cell a claim
narrows is followed by what it has left: `r2c4 loses 6 (left: 1 2 3 4 5)`.
Read every line. The
numbers are the step numbers the guide file's `first`, `last` and `explains`
use.

## 6. Write

Write `guide.json` in the format `$SUDOKU_KIT/docs/guide-file.md` defines.
Its entries cover every step once, in order, as key ideas and fill stretches.

**What the page draws** is the "What the library draws" section of
`$SUDOKU_KIT/docs/guide-file.md`: each key idea as a before grid and an after
grid, nothing struck out, and routine steps in the words only, never as a
change in a grid. Read it before you write the entries.

- **A key idea is one move a solver would name.** It ends in a placed digit or
  a narrowed set, and its `heading` names the move. Use `explains` to name
  only the steps the move is about when its run also holds routine ones.
- **A key idea's words lead with the conclusion** and give only the reason a
  solver could not see at a glance: the one non-obvious fact ("r7c8 is
  bigger than r6c8: they share a column"). Skip the links every solver knows
  (digits in a box do not repeat; a cell on a thermometer is at least the one
  before it). That is usually one or two sentences, never a paragraph per
  link: "Box 6's 9, 8 and 7 each have one place: only one cell is valid for
  the 9, which leaves one for the 8, then the 7". A paragraph is for a
  supposition chain only.
- **A key idea starts at its move** (`explains` in `guide-file.md`): put
  the routine steps before the move in a fill entry ahead of it, whose
  sentence says what they achieved. A key idea that opens with an
  unexplained step is refused (exit 2, naming the entry and step).
- **What is not a key idea.** A move that uses one clue, or only singles,
  goes in a fill. A key idea that an earlier one already covers is dropped:
  its steps fold into a fill, or into that earlier idea's run. Aim for about
  3 to 5 key ideas on a 6x6; with more, say why when you hand the guide
  over.
- **The break-in is flagged** (`break_in: true`) on the first key idea that
  is not routine.
- **A "suppose" argument** ("if this cell were 4, then ... clash") gets a
  `supposition` diagram: the assumed digit, the digits it forces in order,
  and the clash cells. Setup the supposition leans on is its own key idea
  first. Check the chain before you write it: every digit it forces is among
  that cell's candidates at that point (the guide's grid for the idea; the
  `(left: …)` list on the deduction line that last narrowed the cell, read
  as it stands, never added up from removals since the start of the
  record), each forced digit follows from the clue's rule given the digits
  before it, and the chain stops at the first clash, which really breaks the
  clue or house it names. A chain that
  passes through a digit a clue cannot hold beside its partner is false even
  when its conclusion is right: rewrite it, never ship it.
- **A fill stretch is one sentence** for a run of routine steps (singles,
  house completion) between key ideas. It says what the stretch achieved,
  in plain words ("the 9s are placed", "row 7 is finished"), and lists no
  removals: the stretch's collapsed step list carries the detail.
- **Name a clue as the picture draws it.** Two diagonal clues that the
  rules file holds as two ids but the picture draws as one dot at a corner
  are one dot in the words: "the black dot at r78c89", never "the black dots
  r7c8-r8c9 and r7c9-r8c8".
- **Group a list of cells.** Cells that fill a block of rows by columns are
  written as one: "r7c8, r7c9, r8c8 and r8c9" is "r78c89", and "r4c1, r4c2
  and r4c3" is "r4c123". The words use this; the guide file's JSON fields
  keep one cell each, as its format defines.
- **A clue whose digits are forced is a key idea.** When a dot, cage or
  line can hold only one pair or set (a two-cell cage of 3 holds 1 and 2), say
  so with the counting that proves it, at the earliest point a solver could
  see it: it needs only the clues, so it can be the break-in. Its
  `early_removals` carry what it rules out ahead of the record. The record
  rarely states such a fact, because the search proves the same steps cell
  by cell, so look for it in the clues themselves: for each clue, list the
  digit sets its rule allows on its cells and ask whether the houses it sits
  in cut them down to one.
- **Words ahead of the record go in `early_removals`.** When a key idea's
  words rule out a digit the record has not removed by the end of that
  idea's steps, list it in the entry's `early_removals`
  (`{"cell": "r7c8", "digits": [9]}`), so its after grid is without
  the digit and every later grid starts without it. Write no label for
  it. Exit 2 naming a digit already gone means the record removed it
  first: drop the entry. Exit 2 naming the cell's solution digit means the
  words are wrong: fix them.
- Every claim the words make is a step of the record, or true reasoning
  from the puzzle's clues that proves one; a claim no step makes is not
  written.

## 7. Render

```
~/.agents/skills/solve-guide/rerender.sh ~/.local/share/solve-guide/<slug> [-- <carried limits>]
```

It renders `guide.json` against the record with `--max-steps 0`, so it never
searches and a stuck record keeps its stuck point, then copies the page to
the next free `guide-r<n>.html` in the work directory and prints that path.
A fresh name each round matters: a reused one serves Chris the last round
from cache. Flags after `--` go to `solve-guide` as they are (the limits the
record was built under, or `--image` when Chris asks for the original
beside the guide). Exit 2 names what the guide file gets wrong (§ 8 lists
the refusals); fix it and run again. Exit 2 also refuses an image import
(no `original.scl.txt`) and a missing sudokupad-render checkout. Exit 5 is
§ 3's second cause.

**SudokuPad draws the grids.** The command line writes one request per grid
to `grids/grids.json` and builds the page only once `grids/<id>.png` exists
for each; otherwise it exits 6 naming the missing ids. `rerender.sh` then
draws exactly those through sudokupad-render's state mode (the checkout
`$SUDOKUPAD_RENDER` names, default `~/src/sudokupad-render`, replaying
SudokuPad from its HAR): `original.scl.txt` plus the request's arrows, circles
and labels, saved as `grids/<id>.scl.txt`, with the request's digits, marks
and colours entered. Then it runs the command line again. A grid's id hashes
what it draws, so an edit to the words draws nothing and a changed step draws
only the grids it changed. Each PNG gets a `grids/<id>.viewbox` (`x y w h`, 64 units per cell)
beside it, and `grids/board.json` holds `{"top", "left", "cellSize"}`, the
regions' corner on the sheet and the puzzle's stated cell size (`null` when it
states none), for placing marks over a PNG. A change to `original.scl.txt` or
to `render_grids.py` draws every grid again, removing the old PNGs,
`.viewbox` files and `board.json` first. A render failure (exit 1) names the
grid and the action SudokuPad refused; exit 6 after drawing means grids are
still missing, so report it rather than run again.

The HTML page is the guide. Look at every key idea before handing it over:
screenshot the copy
(`shot-scraper <copy> -o ~/.cache/solve-guide/<slug>/guide-check.png --silent`)
and open the image (`flow/claude/VISUAL-INSPECTION.md` § Judging visual work).
Then open the copy for Chris and say which key ideas it has
(`flow/claude/VISUAL-INSPECTION.md` § Showing me a file; anything but exit 0
means he does not see it):

```
~/.agents/skills/computer-use/foreground-title.sh --show <copy> "<part of the copy's <title>>"
```

**A printout only when Chris asks for one.** Add `--pdf` before the `--`:
the page is also printed to `guide-r<n>.pdf` beside it. For a destination he
names, run
`python3 ~/.agents/skills/solve-guide/print_pdf.py <copy> <destination>`,
which refuses a path inside a git work tree, so a named path inside a repo
goes back to him. Open a printout with `wslview <path>`.

## 8. Editing a guide

Chris polishes a guide by hand, or asks for help with it. Start from the
files already there, never from a new search.

- **The source** is `~/.local/share/solve-guide/<slug>/guide.json`, in the
  format `$SUDOKU_KIT/docs/guide-file.md` defines. Edit only that file.
  `out/steps.json` is the step record, `grids/` holds SudokuPad's pictures,
  and `guide-r<n>.html` and `guide-r<n>.pdf` are rendered copies; none of
  them is edited by hand.
- **Safe to change:** a `heading`, a key idea's `paragraphs`, a fill's
  `sentence`, which key idea carries `break_in`, and its `marks`. An entry's
  `first` and `last` may move, and entries may merge or split, as long as
  the entries still cover every step once, in order, and each key idea still
  starts at its first explained step (§ 6's run rule). Words alone redraw no
  grid; a changed mark, step or early removal redraws only the grids it
  touches.
- **Checked by the library** (exit 2, naming the entry, cell and digit; the
  Refusals section of `$SUDOKU_KIT/docs/guide-file.md` has the full list): a
  skipped, repeated or reordered step; more than one break-in; an `explains`
  step outside its entry's run; a key idea whose first step is not one it
  explains; a supposition digit that is not a candidate
  there; an early removal that is no longer a candidate or is the cell's
  solution digit; a missing field, an unknown field, or one of the wrong
  kind.
- **Not checked:** whether the words are true. Reasoning that changes, or an
  entry whose steps move, gets § 6's checks again against `$K
  solve-deductions out`. A changed supposition or `early_removals` must still
  match the words.
- **Re-render** with § 7's command, carrying the record's limits, and open
  the new copy for Chris.
