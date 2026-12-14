---
name: sp-link
description: Hand over a SudokuPad link (sudokupad.app) as SudokuPad's own short URL, checked to load back the same puzzle. Use before giving Chris any SudokuPad link — in chat, a PR, a ticket or a README — and when asked to shorten one.
---

# SudokuPad links

SudokuPad only. SudokuMaker links (sudokumaker.app) are `sm-link`'s. The codec
is **sudokupad-render**'s `sudokupad_render.codec`.

## Hand over a short link, never a full one

Any SudokuPad link handed to Chris — in chat, a PR body, a ticket, a README —
is SudokuPad's own short URL, `https://sudokupad.app/<shortid>`, printed bare
on its own line. Never a long `scl` or `fpuz` link, and never TinyURL.

Mint it with this command, one link per call. Put the source in place of
`<link-or-file>`: a long link, an `scl…` string, or the absolute path of a file
holding one `scl…` string (`.scl` or `.scl.txt`, not `.url.txt`; the command
runs from sudokupad-render's directory).

```
uv run --directory ~/src/sudokupad-render python -c '
import sys, urllib.parse
from sudokupad_render import codec
scl = urllib.parse.unquote(codec.encoded_string(sys.argv[1]))
if not scl.startswith("scl"):
    sys.exit("not an scl payload: nothing minted")
short = codec.shorten(scl)
if codec.load(short) != codec.load(scl):
    sys.exit(f"{short} loads back a different puzzle: hand over no link")
print(codec.BASE_URL + short)
' '<link-or-file>'
```

It prints the short URL only after `codec.load` of the new id returns the same
puzzle. A non-zero exit prints the reason: report it, and hand over no link for
that source. Each mint leaves a public record, so never re-run a failed source
on your own, and never type a short link from memory.

- **Settings:** a `?setting-…` query on the long link is not stored. Append it,
  unchanged, to the short URL.
- **`fpuz…`, `fpuzzles…`, `ctc…` payloads:** the command refuses them, because
  `codec.load` reads only an `scl…` payload back from a short id. Say so and
  hand over no link.
