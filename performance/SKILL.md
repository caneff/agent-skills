---
name: performance
description: Rank the slowest tests against what only they catch, and find code written slowly (process or network calls in loops, repeated parses, quadratic loops). Reports what a measurement or a read shows; changes nothing.
disable-model-invocation: true
argument-hint: "[path]"
---

Two lenses, kept apart in the report because they carry different evidence.
**Test cost** is measured: a recorded run's seconds per test. **Code patterns**
are read, never timed: each row says `read, not timed`.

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
   non-zero is a failed audit, not a timing. The run is a parallel job: declare
   it per `implement/SKILL.md` § Control when a worker runs this.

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

5. **Pass two — judge every row.**
   - **`slow-test`.** Read the test. A sole cover of something that matters
     with a cheap fix (a fixture rebuilt per test, a real sleep, a real network
     call a stub would replace): `fix`. A slow test that covers nothing only it
     covers: `fix`, and name the faster test that owns the behaviour (hand the
     cut to `test-audit`). Slow because the work is slow and the test is the only
     owner: `keep`.
   - **Pattern rows.** Read the loop. Three items or a one-time setup: `keep`.
     Unbounded input or a hot path: `fix`. Say "read, not timed" in `failure`;
     never state seconds for a pattern row.

6. **Write the findings log and render the summary** per
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`. Every row obeys the
   swept repo's `.audit-ignore.md` (`all-audits/harness/IGNORE-FILE.md`). The
   audit reports and changes no file. Metabar: `N flagged · F fix · U unsure`;
   test cost and code patterns as two sections, the load shown at the top of
   the first; a callout for the slowest sole-cover tests.

## Verify against the fixture

`fixtures/repo/` is a small repo, `fixtures/durations.json` a recorded run and
`fixtures/answer-key.json` the key: the slow tests in rank order with what each
alone covers, the suite sum, the test that has no measurement and so no row, and
the five pattern rows with their lines. `audit_test.py` runs the pass over them
with a stubbed clock and a stubbed load; nothing in it times anything.
