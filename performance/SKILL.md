---
name: performance
description: Rank the slowest tests against what only they catch, and find code written slowly (process or network calls in loops, repeated parses, quadratic loops). Reports what a measurement or a read shows; changes nothing.
disable-model-invocation: true
argument-hint: "[path]"
---

Four lenses, kept apart in the report because they carry different evidence.
**Test cost** is measured: a recorded run's seconds per test. **Tool latency**
is measured: the repo's hooks, statusline and narrowed seam, repeated.
**Shipped runtime** is measured: the repo's own timing script against its stored
baseline. **Code patterns** are read, never timed: each row says
`read, not timed`.

**Two passes.** `audit.py` in this skill's directory is pass one, mechanical:
it reads a durations recording and the source and prints findings rows, every
row `bucket: unsure`. The judgment pass reads those rows and assigns the bucket.
Not in the short set.

## Buckets & categories

- **`fix`** — the cost is real and cheap to cut: say how in `failure`.
- **`keep`** — the cost buys something (the only test for a hot path, a loop
  over three items): say what in `failure`.
- **`unsure`** — the evidence does not settle it.

`category`:

- `slow-test` — a test over the floor (1 s), ranked slowest first.
  `extra.seconds`, `extra.rank`, and `extra.sole_covers`: the units no other
  test covers, or `null` when the recording has no per-test coverage map (then
  the judgment pass reads the test and says what it alone catches).
- `slow-suite` — a test file whose measured tests sum over 5 s.
- `tool-latency` — one tool (a hook, the statusline, the narrowed seam), timed
  over repeated runs. `extra.median`, `extra.worst`, `extra.runs`, and the load.
- `shipped-runtime` — one metric of the repo's timing script against its
  baseline. `extra.seconds`, `extra.baseline`, `extra.ratio`, and the load.
- `no-timing-script` — a repo that ships a page or script (sudokupad-scripts,
  penpa-edit, twitch-rules-scroller, sudokumaker-custom-constraints) and holds no
  `perf-baseline.json` naming a script. One row, and nothing else from the
  shipped-runtime lens. The timing script itself is a ticket in that repo, never
  this audit's work.
- `spawn-in-loop`, `network-in-loop` — a process start or network call inside a
  loop.
- `repeated-parse` — a parse of loop-invariant input inside a loop.
- `quadratic-loop` — a loop over a collection inside a loop over the same one,
  or over one the outer loop grows. A membership test on a list in a loop is
  not seen; the judgment pass looks for it.

Pattern rows are a floor, not a census: aliased imports (`import requests as
r`) and non-Python source are not read.

## Run

0. **Applicable.** The code lens reads Python, so run
   `python3 ~/.agents/skills/all-audits/harness/auditlib.py --applicable <repo> --languages Python`;
   `not applicable` ends the audit with that line.

1. **Scope.** Audit `$ARGUMENTS` if given, else per
   `~/.agents/skills/all-audits/SKILL.md`'s Scope section.

2. **The load rule, before any timing.** Read
   `~/.agents/skills/flow/claude/MACHINE-LOAD.md`, then:
   ```sh
   python3 ~/.agents/skills/performance/audit.py --check-load
   ```
   Exit 3 is a refusal: the 1-minute load is above 24, so report
   `performance: refused: <its line>` and stop. Timings from a busy box are not
   reported, and the audit changes no limit to get a number.

3. **The recording: one suite run, never two.** Look for the JUnit XML
   `crap-audit` left at `.scratch/crap-audit/junit.xml` in this sweep. Found:
   use it, and its load is the one this sweep ran under. Not found: run the
   suite once, capped, with a low worker count, and record the larger of the
   load before and after:
   ```sh
   bash ~/.agents/skills/crap-audit/capped-run.sh 6G -- uv run pytest --junitxml=.scratch/performance/junit.xml
   ```
   `capped-run.sh` refuses to run uncapped when `systemd-run` is missing: report
   the audit failed, never fall back to an uncapped run. A suite that exits
   non-zero is a failed audit, not a timing. A run past one core is a parallel job:
   declare it per `implement/SKILL.md` § Control.

4. **Pass one.**
   ```sh
   mkdir -p .scratch/performance
   python3 ~/.agents/skills/performance/audit.py --run <repo> \
     --junit <junit.xml> --load <larger 1-minute load> > .scratch/performance/rows.jsonl
   ```
   A recording of the repo's own tools (a `durations.json` with `covers` built
   from coverage.py dynamic contexts) goes in with `--durations <file>`; its
   shape is in `audit.py`'s docstring and `fixtures/durations.json`.
   **A non-zero exit is a failed audit, never "no findings".** Exit 3 is the
   load refusal, exit 2 an unreadable or stale recording (older than an hour:
   not from this run) or an unreadable source file. A recording with no
   `seconds` for a test gives that test no row; a stderr line says when no
   test was measured at all. Every `slow-test` row carries `load_1min` and
   `max_load`: the load it ran under goes in the report.

5. **Tool latency and shipped runtime.** Skip when the repo has no hooks,
   statusline or seam command and is not one of the four shipping repos. Build
   the tool spec in `.scratch/performance/tools.json`, a list of
   `{"tool": <name>, "file": <path>, "command": <what runs it>}`: each hook the
   repo registers, its statusline, and the command
   `python3 ~/.agents/skills/implement/selector_check.py command --root .` prints
   (the narrowed seam). A hook command must exit 0 on the input you give it. Then:
   ```sh
   python3 ~/.agents/skills/performance/audit.py --time <repo> \
     --tools .scratch/performance/tools.json --runs 5 > .scratch/performance/time-rows.jsonl
   ```
   The load rule of step 2 applies again: `--time` reads the load itself and exits
   3 above the limit, printing no rows. Exit 2 is a failed audit (a tool that
   exits non-zero, a timing script that prints no `{metric: seconds}` JSON object,
   an unreadable baseline), never "no findings". A seam run past one core is a
   parallel job: declare it per `implement/SKILL.md` § Control. The runtime lens
   reads `perf-baseline.json` at the repo root:
   `{"script": "just time", "metrics": {"<name>": <baseline seconds>}}`. The
   script prints `{"<name>": <seconds>}` on stdout; a metric the run did not
   print gets no row. Drop `--tools` to run the runtime lens alone; the repo's
   name (override with `--repo-name`) says whether it applies.

6. **Pass two — judge every row.**
   - **`tool-latency`, `shipped-runtime`.** The number is the evidence. A hook
     on every tool call with a median over about 0.3 s, or a runtime metric well
     above its baseline (ratio over 1.25): `fix`, naming the cause if the tool
     shows one. A slow seam is `keep` when its suites are all needed. At or under
     the baseline: `keep`. Never invent a seconds figure the row lacks.
   - **`no-timing-script`.** `unsure`: say the repo needs a timing script and
     baseline, filed as a ticket in that repo.
   - **`slow-test`.** Read the test. A sole cover of something that matters
     with a cheap fix (a fixture rebuilt per test, a real sleep, a real network
     call a stub would replace): `fix`. A slow test that covers nothing only it
     covers: `fix`, and name the faster test that owns the behaviour (hand the
     cut to `test-audit`). Slow because the work is slow and the test is the only
     owner: `keep`.
   - **Pattern rows.** Read the loop. Three items or a one-time setup: `keep`.
     Unbounded input or a hot path: `fix`. Say "read, not timed" in `failure`;
     never state seconds for a pattern row.

7. **Write the findings log and render the summary** per
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`. Every row obeys the
   swept repo's `.audit-ignore.md` (`all-audits/harness/IGNORE-FILE.md`). The
   audit reports and changes no file. Metabar: `N flagged · F fix · U unsure`;
   test cost, tool latency, shipped runtime and code patterns as sections, the load shown at the top of
   the first; a callout for the slowest sole-cover tests.

## Verify against the fixture

`fixtures/repo/` is a small repo, `fixtures/durations.json` a recorded run and
`fixtures/answer-key.json` the key: the slow tests in rank order with what each
alone covers, the suite sum, the test that has no measurement and so no row, and
the five pattern rows with their lines, the `tool_latency` rows (median and
worst) for `fixtures/tools.json` and the `shipped_runtime` rows against
`fixtures/baseline/perf-baseline.json`. `audit_test.py` runs the pass over them
with a stubbed clock, a stubbed runner and a stubbed load; nothing in it times
anything.
