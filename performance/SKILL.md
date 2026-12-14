---
name: performance
description: Rank the slowest tests against what only they catch, and find code written slowly (process or network calls in loops, repeated parses, quadratic loops). Reports what a measurement or a read shows; changes nothing.
disable-model-invocation: true
argument-hint: "[path]"
---

Four lenses, kept apart in the report because they carry different evidence.
**Test cost** is measured: a recorded run's seconds per test. **Tool latency**
is measured: the repo's hooks, statusline and narrowed seam, repeated.
**Shipped runtime** is measured: the repo's own timing script against its
stored baseline. **Code patterns** are read, never timed: each row says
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
  `extra.seconds`, `extra.rank`, and `extra.sole_covers`: the lines no other
  test ran, as `<file>:<lines>`, read from the per-test coverage contexts
  crap-audit's run records (or a durations file's `covers`). Where no context
  data exists `sole_covers` is `null` and the row says
  `sole coverage: not determined (<why>)`, with the why in
  `extra.sole_covers_why`; the audit promises nothing more than that.
- `slow-suite` — a test file whose measured tests sum over 5 s.
- `tool-latency` — one tool (a hook, the statusline, the narrowed seam), timed
  over repeated runs. `extra.median`, `extra.worst`, `extra.runs`, and the load.
- `shipped-runtime` — one metric of the repo's timing script against its
  baseline. `extra.seconds`, `extra.baseline`, `extra.ratio`, and the load.
- `no-timing-script` — a shipping repo (`SHIPPING_REPOS` in `perf_timing.py`, the
  list's one home) that holds no `perf-baseline.json` naming a script. One
  row, and nothing else from the shipped-runtime lens. The timing script
  itself is a ticket in that repo, never this audit's work.
- `spawn-in-loop`, `network-in-loop` — a process start or network call inside a
  loop.
- `repeated-parse` — a parse of loop-invariant input inside a loop.
- `quadratic-loop` — a loop over a collection inside a loop over the same one,
  or over one the outer loop grows. A membership test on a list in a loop is
  not seen; the judgment pass looks for it.
- `lens-not-run` — a lens that produced no timing or read, and why
  (`extra.lens`, `extra.why`): a repo with no Python for the pattern lens, no
  recording for test cost. It shows as that lens's section note.

Pattern rows are a floor, not a census: aliased imports (`import requests as
r`) and non-Python source are not read.

## Run

The audit runs on a repo in any language: the test-cost lens reads any JUnit
XML, tool latency and shipped runtime time commands, and the pattern lens
says in one row when there is no Python to read.

1. **Scope.** Audit `$ARGUMENTS` if given, else per
   `~/.agents/skills/all-audits/SKILL.md`'s Scope section.

2. **The load rule, before any timing.** Read
   `~/.agents/skills/flow/claude/MACHINE-LOAD.md`, then:
   ```sh
   python3 ~/.agents/skills/performance/audit.py --check-load
   ```
   Exit 3 is a refusal: the 1-minute load is above `MAX_LOAD` in `perf_base.py`
   (the ceiling's one home), so report `performance: refused: <its line>` and
   stop. Timings from a busy box are not reported, and the audit changes no
   limit to get a number.

3. **The recording: one suite run, never two.**
   - **Inside an all-audits sweep** (the prompt names a manifest path), never
     run the suite: crap-audit's run is the recording. Pass your manifest path
     as `--sweep`. When the sweep's `plan.json` shows crap-audit was not
     started, the lens says so at once and waits for nothing; otherwise
     `audit.py` waits up to `WAIT_SECONDS` (540 s, in `perf_record.py`) for
     `.scratch/crap-audit/run.json` stamped with this sweep, reads its
     `junit.xml`, its load and its coverage contexts, and refuses a stamp from
     any other sweep. Run step 4 with a Bash timeout of 600000 ms. When no
     stamp of this sweep appears in time, or crap-audit stamped why it has no
     JUnit file, the test-cost lens emits one `lens-not-run` row saying so
     and no timing. **A recording crap-audit stamped `instrumented`** (its
     plain Node run, under `node-coverage-hook.cjs`, which instruments
     `sudokupad-sync.user.js` and every other listed source as Node loads
     it) is never read as a timing: its durations are inflated, so a
     ranking of them is wrong. The test-cost lens emits one `lens-not-run`
     row saying the run was instrumented, the pattern rows as usual, and
     the audit exits 0. crap-audit keeps the instrumentation, since
     dropping the largest file would blind its scores. So a sweep of a
     plain-Node repo has no test-cost timing; one comes from a run outside
     a sweep, below.
   - **Outside a sweep**, run the suite once, capped, with a low worker
     count, under `--record`, which stamps the larger of the load before and
     after:
     ```sh
     python3 ~/.agents/skills/performance/audit.py \
       --record .scratch/performance -- \
       bash ~/.agents/skills/crap-audit/capped-run.sh 6G -- \
       uv run pytest --junitxml=.scratch/performance/junit.xml
     ```
     A repo not on pytest runs its own runner with its JUnit reporter writing
     `.scratch/performance/junit.xml` (`vitest --reporter=junit
     --outputFile=…`, `node --test --test-reporter=junit
     --test-reporter-destination=…`). A runner with no JUnit output: skip
     `--record` and pass `--no-recording "<why>"` in step 4.
   `capped-run.sh` refuses to run uncapped when `systemd-run` is missing:
   report the audit failed, never fall back to an uncapped run. A suite that
   exits non-zero is a failed audit, not a timing. A run past one core is a
   parallel job: declare it per `implement/SKILL.md` § Control.

4. **Pass one.**
   ```sh
   mkdir -p .scratch/performance
   python3 ~/.agents/skills/performance/audit.py --run <repo> \
     --recording .scratch/crap-audit --sweep <manifest path> \
     > .scratch/performance/rows.jsonl     # in a sweep
   python3 ~/.agents/skills/performance/audit.py --run <repo> \
     --recording .scratch/performance > .scratch/performance/rows.jsonl
   ```
   A recording of the repo's own tools (a `durations.json` with `covers`)
   goes in with `--durations <file>`; its shape is in `audit.py`'s docstring
   and `fixtures/durations.json`. **A non-zero exit is a failed audit, never
   "no findings".** Exit 3 is the load refusal; exit 2 an unreadable, stale or
   failed recording, a recording with no load, one where no test was
   measured, or an unreadable source file; exit 1 a bad command line. A test
   with no `seconds` gets no row. `measured, none over the floor` on stderr is
   a fast suite. Every `slow-test` row carries `load_1min` and `max_load`: the
   load it ran under goes in the report.

5. **Tool latency and shipped runtime.** Skip when the repo has no hooks,
   statusline or seam command and is not a shipping repo. Build the tool spec
   in `.scratch/performance/tools.json`, a list of
   `{"tool": <name>, "file": <path>, "command": <what runs it>}`: each hook
   the repo registers, its statusline, and the command that
   `python3 ~/.agents/skills/implement/selector_check.py command --root .`
   prints (the narrowed seam). A hook command must exit 0 on the input you
   give it. Then:
   ```sh
   python3 ~/.agents/skills/performance/audit.py --time <repo> \
     --tools .scratch/performance/tools.json --runs 5 \
     > .scratch/performance/time-rows.jsonl
   ```
   The load rule of step 2 applies again: `--time` reads the load itself and
   exits 3 above the limit, printing no rows. Exit 2 is a failed audit (a tool
   that exits non-zero, an empty tool spec, a timing script that prints no
   `{metric: seconds}` JSON object or none of the baseline's metrics, an
   unreadable baseline, nothing to time at all), never "no findings"; `--runs`
   under 1 is a usage error. A seam run past one core is a parallel job:
   declare it per `implement/SKILL.md` § Control. The runtime lens reads
   `perf-baseline.json` at the repo root:
   `{"script": "just time", "metrics": {"<name>": <baseline seconds>}}`. The
   script prints `{"<name>": <seconds>}` on stdout; a metric the run did not
   print gets no row. Drop `--tools` to run the runtime lens alone. The repo's
   name, read from its origin remote (a sweep's `checkout` directory keeps
   it), says whether the lens applies; `--repo-name` overrides it.

6. **Pass two — judge every row.**
   - **`tool-latency`, `shipped-runtime`.** The number is the evidence. A hook
     on every tool call with a median over about 0.3 s, or a runtime metric
     well above its baseline (ratio over 1.25): `fix`, naming the cause if the
     tool shows one. A slow seam is `keep` when its suites are all needed. At
     or under the baseline: `keep`. Never invent a seconds figure the row
     lacks.
   - **`no-timing-script`.** `unsure`: say the repo needs a timing script and
     baseline, filed as a ticket in that repo.
   - **`slow-test`.** Read the test. A sole cover of something that matters
     with a cheap fix (a fixture rebuilt per test, a real sleep, a real network
     call a stub would replace): `fix`. A slow test that covers nothing only it
     covers: `fix`, and name the faster test that owns the behaviour (hand the
     cut to `test-audit`). Slow because the work is slow and the test is the
     only owner: `keep`. When sole coverage is not determined, say so; never
     guess what the test alone covers.
   - **Pattern rows.** Read the loop. Three items or a one-time setup: `keep`.
     Unbounded input or a hot path: `fix`. Say "read, not timed" in `failure`;
     never state seconds for a pattern row.
   - **`lens-not-run`.** `unsure`, its why as the section's note.

7. **Write the findings log and render the summary** per
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`. Every row obeys the
   swept repo's `.audit-ignore.md` (`all-audits/harness/IGNORE-FILE.md`). The
   audit reports and changes no file. Metabar:
   `F fix · U unsure`, since `keep` is not actionable
   (`findings-schema.md`, *Actionable only*); test cost, tool latency, shipped
   runtime and code patterns as sections, the load shown at the top of the
   first; a callout for the slowest sole-cover tests.

## Verify against the fixture

`fixtures/repo/` is a small repo, `fixtures/durations.json` a recorded run and
`fixtures/answer-key.json` the key: the slow tests in rank order with what each
alone covers, the suite sum, the test that has no measurement and so no row,
the five pattern rows with their lines, the `tool_latency` rows (median and
worst) for `fixtures/tools.json` and the `shipped_runtime` rows against
`fixtures/baseline/perf-baseline.json`. `fixtures/contexts/` is a captured
coverage.py run with per-test contexts (`coveragerc` names the command) and
its JUnit file. `audit_test.py` and `audit_record_test.py` run the pass over
them; no duration they assert on comes from timing a project's suite.
