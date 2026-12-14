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

A link that is already short (`https://sudokupad.app/<shortid>`) is handed
over as it is: minting again only adds a second record.

Mint from a long link with this command, one link per call. Put the source in
place of `<link-or-file>`: a long link (`scl`, `ctc`, `fpuz`), an encoded
string, or the absolute path of a file holding one `scl…` string (`.scl` or
`.scl.txt`, not `.url.txt`; the command runs from sudokupad-render's
directory).

```
uv run --directory ~/src/sudokupad-render python -c '
import sys, urllib.parse, urllib.request
from sudokupad_render import codec
src = sys.argv[1]
payload = urllib.parse.unquote(codec.encoded_string(src))
puzzle = codec.load(payload)
scl = payload if payload.startswith("scl") else codec.dump_scl(puzzle)
short = codec.shorten(scl)
# fetched here: codec.load reads an id starting scl/ctc/fpuz as a payload
with urllib.request.urlopen(f"{codec.BASE_URL}api/puzzle/{short}") as r:
    back = r.read().decode().strip()
if codec.load(back) != puzzle:
    sys.exit(f"{short} loads back a different puzzle: hand over no link")
query = urllib.parse.urlsplit(src).query if "://" in src else ""
settings = "&".join(p for p in query.split("&") if p.startswith("setting-"))
print(codec.BASE_URL + short + ("?" + settings if settings else ""))
' '<link-or-file>'
```

It prints the short URL only after `codec.load` of what the new id serves gives
the same puzzle, with the long link's `?setting-…` queries carried over. A non-zero exit
prints the reason: report it, and hand over no link for that source. Each mint
leaves a public record, so never re-run a failed source on your own, and never
type a short link from memory.
