# Running agy reviews as headless Neon sessions

On `agy`, the three review axes run through `invoke_subagent` on `pro`. They
don't run as separate headless `agy -p` sessions pinned to Gemini Neon XHigh.

## Why this is out of scope

The idea came from a trial on 2026-12-21 in which Neon XHigh won 5 of 5 blind
pairs. Its opponent was Hydrogen XHigh, and `pro` had already moved to Helium
XHigh. In the rerun against Helium, Neon won 2 of 5, mostly by small margins,
and took twice as long (811 s against 404 s on average).

A subagent can't be pinned to Neon by name, so the move needs a second review
launcher, with its own time limit and its own check that an axis really ran.
The rerun shows no gain that pays for that. The cost of staying is Neon's
occasional deeper catch: it alone found the push that would have deleted a prod
branch.

The method, tables and limits are in
`docs/research/2026-12-21-agy-reviewer-trial.md`.

Revisit if `pro` moves to another model, or if `invoke_subagent` can name Neon
directly.

## Prior requests

- #3186 — "agy reviews: run the three axes as headless Neon sessions, drop --review-model" (closed 2026-12-23, Chris)
