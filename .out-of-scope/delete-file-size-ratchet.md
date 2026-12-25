# Deleting the 20 KB file-size ratchet

The file-size cap (`tests/check-file-size.py`, `docs/agents/ratchet.md`) stays.

## Why this is out of scope

The case for deleting it, from a Gemini fresh-eyes review on 2026-12-15, was
true about its first two days. It forced 55 "Ratchet: split" commits from
2026-12-13 on, and the split audit
(`docs/research/2026-12-14-ratchet-split-audit.md`) found only 4 of 14 source
splits clean. It also split vendored skills that upstream updates would need
to merge.

All of that came before spec #2773 changed the rules, which landed on
2026-12-14:

- A split must follow a sound seam, and the split gate refuses one that
  leaves old-path callers or private imports (#2779).
- A file can stay whole with a written reason. Its line may then grow, and the
  ratchet never files for it again (#2777).
- Vendored skills are exempt (#2778). `humanizer` is whole again; `visual-plan`,
  `visual-recap` and `prompt-master` were whole then and are since deleted.

The cap still costs something inside feature work. On 2026-12-15, after the
reform, seven files tripped it in that day's sessions, and two feature PRs
split a test file to get under it (#2884, #2887). 56 capped files sit within
15% of the cap. #2844 now lets such a change list the file as owed instead,
so the split waits for the standing ratchet ticket.

The real damage was the unclean splits already in the tree. #2878 (source
modules) and #2879 (test files) repair or refold them. Deleting the cap would
not touch them.

Revisit if the reformed ratchet produces another unsound split, or if
kept-whole lines pile up with no reasons worth reading.

## Prior requests

- #2844 — "Evaluate killing the 20 KB file-size ratchet" (2026-12-15, Chris: deletion rejected; reopened, narrowed to listing a crossed file as owed)
- #2841 — "Design: how to split tests/all.sh under the file-size cap" (closed 2026-12-15: kept whole is an end state)
