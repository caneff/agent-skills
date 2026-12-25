---
name: sm-link
description: Inspect, edit and hand over SudokuMaker puzzle links (sudokumaker.app) — mint a short link to give Chris, report a link's size, givens, ring state, entered cells, constraints and verdict, or decode a link to JSON, edit it, and encode it back. Use when asked to decode, inspect, check, edit, or rebuild a SudokuMaker link, or to check whether a link is safe to share.
---

# SudokuMaker links

One script, `sm_link.py` beside this file, does the inspect, decode and encode
work on **sudoku-kit**'s codec, which reads both payload formats the app writes
(`D`, raw deflate, and the older `N`, lz-string) and resolves short links. Run
it under sudoku-kit's environment (`SM` below is that command). Never write a
fresh decoder — a hand-rolled lzstring round trip is how the same eight scratch
scripts get written again.

```
SM="uv run --directory $HOME/src/sudoku-kit python $HOME/.agents/skills/sm-link/sm_link.py"
```

SudokuMaker only. SudokuPad links (`scl` prefix, a different app) are a
different format; `sp-link` handles those.

## Inspect a link

```
$SM inspect '<link>' ['<link>' ...]
```

A link is a full link, a bare payload, a short link
(`https://sudokumaker.app/p/<id>`, one GET to resolve it) or a file holding
one. Links come as arguments or on stdin, one per line. A batch costs one
startup, so pass them all at once. One line per link:

```
11x11 · 121 cells · 37 givens · ring: 27/40 · entered: 0 · types {0,1,301,1000,2000}
```

A link that fails is named on stderr, the rest still print, and the exit is 1.
A missing `width` is read as 9, since the app leaves it out of a classic 9x9;
a `width` that is not an integer is an error. The `ring` field is left out
when the cell count does not fit the board.

- **ring** — how much of the outer ring is filled. Edge-clue puzzles (Numbered
  Rooms, Skyscraper) keep their outside clues there, so a full ring means every
  outside clue is spelled out. Reported, not judged.
- **entered** — non-given cells holding a value or a pencil mark. **Anything
  above 0 means a shared link opens with work already done**, unless the ring
  holds the clues on purpose.
- **types** — the constraint type ids present. There is no solve verdict:
  nothing here runs a solver.

## Edit a link

```
$SM decode '<link>' board.json
$SM encode board.json link.txt
```

`decode` also accepts a file holding a link or a short link. Either path may be
`-` for stdin or stdout. `encode` writes an `N` link and refuses one that does
not decode back to the document.

The round trip preserves the **document**, not the link text: a link the app
wrote and a link written here can compress differently and still open the same
puzzle. Compare decoded documents, never link strings.

## Hand over a short link, never a full one

Any link handed to Chris — in chat, a PR body, a ticket, a README — is a
SudokuMaker short link, `https://sudokumaker.app/p/<id>`, printed bare on its
own line (Chris, 2026-10-22). A full link is a ~10 KB blob: unreadable, and
truncated in a reply, so one never appears in chat.

Mint the short link from a full link or from a file holding one, **one source
per call** (Chris, 2026-11-15: "we shouldnt batch more than 1 at a time"):

```
uv run --directory ~/src/sudoku-kit python -m sudoku_kit.link_codec shorten '<link-or-file>'
```

The next call starts only after the previous one has returned. SudokuMaker
rate-limits `POST /api/puzzles`: a 22-link batch got a
`429 Too Many Requests` on the 4th. The app posts one puzzle per request, so
batching saves SudokuMaker nothing.

- **Interval:** wait 10 seconds between `shorten` calls.
- **On a 429:** the command waits the server's `Retry-After` (60 seconds when it
  sends none, refused at once over 300) and retries once by itself, saying so on
  stderr, so give the call a timeout above 6 minutes. If it still exits non-zero,
  stop and report. Do not probe the limit: every test mint leaves a record on
  SudokuMaker's server.

Each call prints one short link and checks that the new id resolves back to
the payload it sent. A non-zero exit prints the reason to stderr: report it,
and hand over no link for that source. Links from earlier calls are already
minted: keep them. Never re-run a failed
source on your own, since a second run mints a second record. Never type a
short link from memory.

Which link files a repo commits, and whether they hold full or short links, is
that repo's own `AGENTS.md` rule, not this skill's.

## Before sharing a link

Check `entered: 0` and a ring that is not full. In
**sudokumaker-custom-constraints**, `just check` gates both across every shipped
`PUZZLE_LINK*.txt`, and
`sudokumaker-custom-constraints/docs/share-checklist.md` carries what a gate
cannot test. A non-given cell must never hold a solution digit or a hidden
clue — that ships a board with the answer typed in. Do not fill the whole
ring either; most outside-clue cells stay blank. Verify with a decode that
non-given cells are `{}` and the ring is sparse before calling a link
share-ready.

Two exceptions:

- Pencilmarks the owner asks for by name ("add the pencilmarks too") are
  candidates, not values, and are wanted.
- A ring carved to CP-SAT minimality is "mostly blank" by definition (owner
  ruling, sudokumaker-custom-constraints #286) — do not re-derive or thin it.

## Where the app and its wire format live

SudokuMaker lives at sudokumaker.app — sudokumaker.com is a parked domain. For
wire-format questions, read the app's `main-*.js` bundle (live fetch, or the
HAR under `examples/_shared` in **sudokumaker-custom-constraints**), and check
**sudoku-kit**'s `link_codec.py` docstring before re-deriving it.

## Stripping a board for timing

`examples/_shared/searchable_link.py` in **sudokumaker-custom-constraints** empties a
board so the app's solver actually searches:

```
uv run examples/_shared/searchable_link.py empty|strip <src> <out>
```

`empty` clears inner non-given cells and keeps the ring (edge clues live there);
`strip` clears every non-given cell. Timing a board with entered values is not a
timing — the app reports a verdict "based on already entered values" instead of
solving.

## Swapping constraint code

Each example's own `build_link.py` does this, using
`examples/_shared/link_swap.py`. Edit the builder and re-run it; there is no
generic swap command.

## Comparing a link against its example

Do not hand-roll this. Two checks already exist in
**sudokumaker-custom-constraints**:

- `lanes.Lane.check` runs at build time and asserts the link decodes back to
  the built document and ships exactly the components its embedded backend
  registers.
- `examples/_shared/check_layout.py` checks the components of every committed
  link (`uv run examples/_shared/check_layout.py`, also in `just check`). For one
  link file, run this from that repo; it prints one violation string per stale
  component set:

  ```
  PYTHONPATH=examples/_shared uv run python -c 'import pathlib, sys; from link_checks import CommittedLink, check_components; from sudoku_kit.link_codec import decode_puzzle; d, p = (pathlib.Path(a).resolve() for a in sys.argv[1:]); print(check_components(CommittedLink.of(d, p, decode_puzzle(p.read_text().strip())["puzzle"], frozenset()), None))' <example-dir> <link-file>
  ```

Registration is detected lexically by `examples/_shared/component_scan.py`
(`new <Name>Component`), so an aliased or dynamic registration is invisible to
both checks.
