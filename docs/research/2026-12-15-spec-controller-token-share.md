# Spec-run controller: the mechanical share of its tokens (2026-12-15)

Measured for #2356 (a deterministic supervisor for spec runs), whose gate
check found its cited controller errors had not recurred. The open question
was what a supervisor would save in tokens, which the friction log cannot show.

## Result

Across the four spec runs since subagent slices landed (#2381, 2026-12-11),
about half of the controller session's turns and tokens go to mechanical
steps, and the controller is 31–67% of a run's tokens (45% pooled: 16.6M of
37.1M weighted). Mechanical controller work is therefore about a fifth of a
spec run's total cost pooled, 15–33% per run.

| Run | Controller turns | Mechanical turns | Mechanical share (weighted) | Controller share of run |
| --- | ---: | ---: | ---: | ---: |
| spec-2476 (agent-skills) | 268 | 134 (50%) | 49% | 42% |
| spec-1644 (sudokupad-scripts) | 131 | 63 (48%) | 49% | 48% |
| spec-1650 (sudokupad-scripts) | 129 | 62 (48%) | 49% | 31% |
| spec-2773 (agent-skills) | 194 | 92 (48%) | 45% | 67% |

Turn shares do not depend on the token weights; the weighted shares do and
agree with them.

## Why the volume is so large

The tokens are context re-read, not work. Every controller turn re-reads the
whole session, and the session is large from the start.

| Run | Turns | Context per turn, mean | First quarter → last quarter | Output, whole run | Wall clock |
| --- | ---: | ---: | --- | ---: | --- |
| spec-2476 | 268 | 204k | 118k → 217k | 123k | 2h56 |
| spec-1644 | 131 | 173k | 94k → 246k | 64k | 1h11 |
| spec-1650 | 129 | 168k | 97k → 242k | 55k | 1h30 |
| spec-2773 | 194 | 182k | 105k → 265k | 90k | 1h57 |

The first turn already carries 59–64k (system prompt, `CLAUDE.md` chain, the
`implement-spec` skill). All four sessions ran on Opus 5.5. Cost is therefore
turn count × context size, and a mechanical turn (one `runfile.py` call)
costs as much as a judgment turn. The levers are fewer turns (one call that
does a whole mechanical step) and a smaller context (a controller that holds
only the judgment), which is what a supervisor would do to both.

## Where the controller's tokens go (all four runs)

| Category | Turns | Weighted share |
| --- | ---: | ---: |
| Bash running orchestration tools (`runfile.py`, `loop.py`, `job-run`, `gh`, `git`, `pr_settle`, `selector_check`, `merge-cleanup`, …) | 329 | 45% |
| Other Bash | 190 | 28% |
| Text-only turns (reports, waits) | 149 | 20% |
| `Agent` dispatch | 18 | 3% |
| `SendMessage` | 17 | 2% |
| Everything else | 20 | 2% |

"Other Bash" is counted as judgment above, but a split of its commands shows
about 39 of 191 are `sed`/`grep` reads of skill prose (`SKILL.md`,
`references/`, `AGENTS.md`) and 69 read job output or scratch files. Counting
those as mechanical puts the mechanical share nearer 60%.

## Method

- Controller transcript: the session whose `/implement-spec` command args name
  the spec, under `~/.claude/projects/*spec-<n>/`. Subagent transcripts are
  that session's `subagents/*.jsonl`.
- A turn is one assistant message id; usage is deduplicated by id (Claude Code
  writes one line per content block). A turn's usage is split evenly across its
  tool calls; a turn with no tool call is "text-only".
- A Bash call is orchestration when its command names one of the tools in the
  first table row. A `Read` or `sed` of a skill's Markdown is prose loading.
- Weighted tokens = input + 1.25 × cache write + 0.1 × cache read + 5 × output.
  These ratios are from recall of Anthropic's price sheet, not checked; they
  change the weighted column only.
- The script was a one-off in the session scratchpad, not kept.

## What this does not show

- Removing mechanical turns also shrinks the context every remaining turn
  re-reads, so the saving could exceed the mechanical share; a supervisor's own
  judgment calls would add some back. Neither was modelled.
- Four runs, two repos. spec-2773's high controller share is partly its idle
  dispatch tick under the memory budget (friction log, 2026-12-14).
