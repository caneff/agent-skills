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

## What batching mechanical steps would remove

A count of the same four transcripts (722 controller turns, 17 slices) by
recurring step:

- **Removable by batching: about 5–7 turns per slice, 13–16% of turns.**
  - Dispatch: about 5 turns today, down to 2.
  - Merge, `merge-cleanup`, `runfile.py land` and `loop.py hub`: 2–4 turns, down to 1.
  - The mechanical core of the PR-up check: down to 1 call.
  - A `job-run` wake that carries its output tail: saves about 2 turns per slice.
  - Stale wakes: 11 no-op turns.
- **Not removable by batching:**
  - Wakes and waits: 149 text-only turns, 21%. Job-output reads: 37 turns, 5%.
  - Investigation: 282 turns, 39%, reading diffs, skill prose, `git` and `gh`.
  - Spec-level review and fix rounds: about 40–50 turns per run.
- **Tools that exist but went unused:**
  - `loop.py sweep`, `loop.py landing`, `loop.py box`, `runfile.py resume`
    and `resolve-controller` had zero calls. `box` was redone by hand with
    `uptime`/`free`.
  - `pr_settle --merge` does not print the merge sha. All 23 merges were
    followed by a `gh pr view` to fetch it, then the sha was copied into
    `runfile.py land`.
  - `implement-dispatch`'s `--clump` and `--spec` went unused. The controller
    ran `implement-dispatch` per ticket, looked up worktrees with `git
    worktree list`, and ran `runfile.py clump` by hand.
  - The controller re-read `implement/SKILL.md` § The merge at several
    offsets in several slices.

The counts come from heuristic step labels, ±2 per step. Loops make command
counts slight undercounts.

## Across the whole chain

The same split, run on every session kind since 2026-12-01. Two rules are
reported:

- **N:** this note's rule. An orchestration tool named anywhere in a Bash
  command counts as mechanical.
- **R:** stricter. The tool must be the command run; `git`/`gh` read verbs
  count as judgment; `sed`/`cat`/`grep` of procedure docs count as mechanical.

N reproduces the controller figures above.

| Session kind | Sessions | Mean turns | Mean context | Mechanical weighted, N / R |
| --- | ---: | ---: | ---: | ---: |
| Spec controller | 4 | 131–268 | 168–204k | 44–52% |
| Spec slice worker | 17 | 41 | 101k | 47% / 34% |
| Spec-run diff-reviewer | 12 | 15 | 81k | 25% / 18% |
| Spec-run fanout, fix and end-to-end workers | 7 | 29 | 101k | 17% / 16% |
| Standalone `/implement` worker | 8 | 49 | 166k | 53% / 41% |
| `drain` `/implement` worker | 8 | 42 | 152k | 42% / 38% |
| Reviewers under `/implement` and `drain` | 48 | 11–13 | 45–47k | 27–37% / 26–30% |
| `multi-axis-code-review` orchestrating window | 9 | 10 | 143k | 53% / 40% |
| `drain` headless chooser and extra-runs judge | 16 | 2–3 | 39k | about 0% (R) |

As a share of total cost:

- **Spec run:** mechanical is 43% (N) or 36% (R) of the whole run. The
  controller holds about 22 points and slice workers about 16.
- **`drain` ticket:** 37% (N) or 34% (R).
- **Standalone ticket:** 49% (N) or 38% (R).
- **Review overall** is about 27% of a ticket and mostly judgment. Its
  mechanical part is reading the brief and `review_ledger`, in short
  low-context sessions.

The top mechanical commands in workers are:

- `git add`, `git fetch` and `git commit`;
- `job-run`, `review_ledger` and `pr_settle`;
- `SendMessage`, `Skill` loads and skill-doc reads.

Each runs at 100–170k context per turn.

Caveats:

- Samples are 8 sessions per kind, evenly spaced by date and biased toward
  finished sessions.
- A reviewer reading a changed `SKILL.md` under review counts as prose
  loading here.
- The method and scripts were one-off, in the session scratchpad.

## What batching would remove from workers

The same count was run on 8 `drain` workers, 8 standalone workers and 8 spec
slice workers. About 46–51% of worker turns are mechanical.

**Sequences that repeat on every ticket:**

1. **Review launch, 3–4 turns:**
   - usage gates and `review_ledger append --type codex-gate`;
   - diff capture;
   - `render-brief.py` for each axis;
   - `gh issue view`;
   - then `Agent`.
2. **PR tail, a median of 3–6 turns:**
   - `stale_refs.py`, `pre-report-gate.sh` and `git push`;
   - `gh pr create`, `pr_settle.py` and `gh pr view --json closingIssuesReferences`;
   - `merge-cleanup --dry-run`.

   22 of 24 sessions ran these in 2–3 separate turns.
3. **Post-fix revalidation, a median of 4–6 turns, 1–3 times per ticket:**
   - `git fetch`, merging the default branch and `selector_check command`;
   - a `job-run` of the narrowed seam;
   - reading the output, then the gate.
4. **Mutation pass.** `witness-check.sh` runs once per mutation through an
   improvised shell function, often after a `--help`, then `review_ledger
   disposition`.
5. **Job output reads.** 0.5–2.6 turns per ticket after a `job-run` or
   reviewer wake.
6. **Standalone workers only.** One `ToolSearch` per ticket to load the
   `SendMessage` schema.

**Estimated saving from one call per sequence:** about 8 turns per ticket,
17–19% of worker turns:

| Worker | Turns removed | Share of turns |
| --- | ---: | ---: |
| `drain` | 8–10 of 42 | about 21% |
| Standalone | 10–13 of 49 | about 22% |
| Slice | 5–7 of 44 | about 13% |

The judgment turns stay: writing the PR body and deciding fixes.

**Not measured:**

- the weighted token cost of these turns;
- whether reviewer wake turns can merge;
- slice phase boundaries, which are approximate.
