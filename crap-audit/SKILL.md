---
name: crap-audit
description: Score every function's CRAP (Change Risk Anti-Patterns — complexity squared times uncovered fraction cubed, plus complexity) from a fresh test run and rank the real risk hotspots. Slash-only.
disable-model-invocation: true
argument-hint: "[path]"
---

Run the repo's own test suite fresh with branch coverage, measure
complexity, and join the two into a per-function CRAP score:
`complexity² × (1 − coverage)³ + complexity`, `coverage = min(statement%,
branch%) / 100`. High CRAP means a function is both likely to break on a
change and unlikely to be caught by a test — the two properties multiply,
not add, so a function needs to be *both* complex *and* undertested to rank
high. `audit.py`'s `score` does this math for every language this skill
supports; only the input side (`normalize` for Python, `normalize_ts` for
TypeScript) differs — the work here is getting real, fresh tool output and
turning the ranking into a report.

**Python** repos: radon (`cc -j`) + coverage.py (`coverage json`), joined by
`audit.py`'s `normalize`. **TypeScript** repos (Vitest or Jest): a single
tool, `@barney-media/crap-typescript-core`, via its `npx`-invoked CLI
(`@barney-media/crap-typescript`), read by `audit.py`'s `normalize_ts`. Its
coverage rule was verified to match this skill's exactly — see "TypeScript
path" below — so both languages feed the same unmodified `score()`.

**One pass, not two.** Unlike the vulture/mutmut/jscpd-backed audits in this
family, CRAP's arithmetic is fully deterministic — there's no judgment call
between "the tool flagged it" and "it's really a hotspot" the way dead-code
sorts `dead` from `dynamic`. The judgment this skill does is upstream of the
score: discovering the right test command, keeping scope to real source, and
failing loudly rather than scoring on stale or partial data.

## Buckets & categories

- **`critical`** — CRAP ≥ 30 (Uncle Bob's classic gate).
- **`hotspot`** — CRAP ≥ the floor (15) but below 30.

Below the floor, a function isn't reported as a finding at all — see
"Under-floor" below.

`category` names which term dominates the score: **`low-coverage`** when the
coverage penalty (`complexity² × (1 − coverage)³`) is at least as large as
the flat `complexity` term, **`high-complexity`** otherwise. A
`high-complexity` finding is well-tested but still risky because it's hard
to reason about; a `low-coverage` finding is the more urgent kind — the test
suite isn't watching it at all.

## Run

1. **Scope tight.** Audit `$ARGUMENTS` if given, else the current working
   directory. Exclude tests, fixtures, generated code, and vendored/
   dependency trees from both the complexity scan and the coverage run —
   they inflate or deflate scores for code nobody is asking about:
   `**/test_*.py`, `**/*_test.py`, `**/*.test.ts`, `**/*.spec.ts`,
   `**/tests/*`, `**/__tests__/*`, `**/fixtures/*`, `node_modules`, `.venv`,
   `dist`, `vendor`, build output, lockfiles, `.git/`, `worktrees/`, and
   anything the repo itself marks generated (`# generated`/`@generated`
   headers, `*_pb2.py`, migration folders). TypeScript: `crap-typescript`
   already excludes test/spec files, `__tests__/`, `dist/`, `coverage/`, and
   `node_modules/` by default — its `--exclude`/`--exclude-path-regex`
   flags are for anything beyond that baseline.

2. **Detect the language, then discover the test command by judgment.**
   TypeScript if the scope has a `package.json` plus a `tsconfig.json` or
   `.ts`/`.tsx` source files and no Python project marker takes priority;
   a JavaScript-only repo (`package.json`, `.js`/`.mjs` sources, tests on
   `node --test`) takes "Plain Node path" below; Python
   (`pyproject.toml`/`setup.py`/`.py` sources) otherwise. A mixed
   repo audits both, one pass each, same report.

   - **Python:** a `Makefile` target named `test`/`coverage`, a
     `test`/`coverage` script in `package.json` (a Python subproject driven
     from npm), or instructions in `AGENTS.md`/`CONTRIBUTING.md`. Falls back
     to:
     ```sh
     mkdir -p .scratch/crap-audit
     python3 ~/.agents/skills/performance/audit.py \
       --record .scratch/crap-audit [--sweep <manifest path>] \
       --contexts .coverage -- \
       uv run coverage run --rcfile=.scratch/crap-audit/coveragerc \
       -m pytest --junitxml=.scratch/crap-audit/junit.xml
     uv run coverage json --rcfile=.scratch/crap-audit/coveragerc -o coverage.json
     ```
     `.scratch/crap-audit/coveragerc` is `[run]` with `branch = True`,
     `dynamic_context = test_function` and the step 1 exclusions as `omit`.
     If the repo already tracks a `.coveragerc`/`[tool.coverage]` config,
     drop `--rcfile` and respect its `omit`/`source` settings instead of
     overriding them — don't fight a repo's own exclusion list, add the
     audit's own exclusions (fixtures/vendored/generated) on top of it if
     missing.

     `--record` wraps whichever test command runs (the fallback or the
     repo's own, which must then write `.scratch/crap-audit/junit.xml`): it
     passes the suite's exit code through and stamps
     `.scratch/crap-audit/run.json` with the load the suite ran under, its
     start and end, and the coverage data. That stamp is `performance`'s
     recording: inside an all-audits sweep, pass your manifest path as
     `--sweep`, and `performance` reads this run instead of starting a second
     suite. A sweep run that writes no JUnit file (the TypeScript path below)
     still stamps why, so `performance` does not wait for one:
     ```sh
     python3 ~/.agents/skills/performance/audit.py --record .scratch/crap-audit \
       --sweep <manifest path> --why "crap-typescript drives the run: no JUnit file"
     ```
   - **TypeScript:** don't discover a bespoke test command — the
     `crap-typescript` CLI (see step 4) drives the test run itself, via its
     own `--test-runner auto|vitest|jest` detection. Only check that the
     coverage flags it needs are reachable: Vitest needs
     `coverage.provider: 'istanbul'` in `vitest.config.ts` (its *default*
     provider, `v8`, does not emit the Istanbul-shaped
     `fnMap`/`branchMap`/`statementMap` this whole pipeline depends on — a
     repo on the `v8` provider needs that one-line config change, or the
     tool falls back to no coverage and every function scores `cov: null`);
     Jest's default `coverageProvider: "babel"` already produces this shape,
     nothing to add. If neither config is present and the repo can't be
     changed, use the ESLint/Istanbul fallback in "TypeScript path" below
     instead.

3. **Run fresh, every time.** Never reuse a stale `coverage.json` /
   `.coverage` / `coverage-final.json` file lying around in the repo —
   coverage numbers from a run before the current diff are worse than no
   numbers, because they look authoritative (Python: delete `coverage.json`
   first; TypeScript: delete the `coverage/` directory the test runner
   writes to before invoking `crap-typescript`, which otherwise may reuse
   it). **Fail loudly and stop** — no partial score, no silent fallback to a
   stale file — if: the test command exits non-zero for reasons other than
   the CRAP threshold itself, coverage collection produces no coverage data
   at all, the complexity tool errors out, or (Python) radon and
   coverage.json share no file keys at all — `normalize` raises `ValueError`
   for that last case rather than silently scoring every function 0%/0%.
   `normalize` also raises when only *some* radon files fail to join and the
   failure looks like the same file under two path spellings (its basename
   collides with an otherwise-unmatched coverage file) rather than a file
   that's genuinely never imported by the test run.
   Report exactly what failed and why; this audit needs real inputs to mean
   anything.

4. **Run the language's complexity+coverage tool.** Make `<report-dir>`
   once, as `~/.agents/skills/all-audits/harness/AUDIT-RUN.md`'s
   write-and-deliver step says; every scratch file below and step 6's
   deliverables go in it.

   Python — radon for complexity, joined to the coverage.json from step 3.
   **`<scope>` here must be cwd-relative, exactly matching what step 3's
   `coverage json` wrote its file keys as** — coverage.py's keys are always
   cwd-relative, and radon's `cc -j` keys mirror whatever path string it was
   invoked with verbatim. Run both from the same directory and pass the same
   relative path to both; an absolute `<scope>` here (e.g. from
   `$ARGUMENTS`) makes every radon key miss every coverage key, and
   `normalize` raises loudly on that rather than silently scoring
   everything 0%/0%. That guard catches a *total* mismatch only — if some
   keys join and some don't (radon's scope is wider than coverage.py's
   `source`/`omit`, say), the unmatched files score 0%/0% silently and read
   as real findings. Compare the two key sets yourself when radon's scope
   and the coverage config were not derived from the same path:
   ```sh
   uvx radon@6.0.1 cc -j <scope> \
     --exclude "*/node_modules/*,*/.venv/*,*/dist/*,*/vendor/*,*/.git/*,*/build/*,*/worktrees/*,*/.scratch/*,test_*,*_test.py,*/test_*,*/*_test.py,tests/*,*/tests/*,fixtures/*,*/fixtures/*" \
     > <report-dir>/radon.json
   ```

   The radon command is exact-pinned to the version `uv.lock` holds: the
   auto-mode classifier denied the unpinned form as running external code
   (#1983). A version bump edits that command, the radon allow rule in
   `flow/claude/settings.json` and its autoMode entry together;
   `flow/settings-rules.test.sh` fails if they drift.

   TypeScript — `@barney-media/crap-typescript`, exact-pinned via `npx`
   (never a bare unpinned `npx crap-typescript`, which floats to whatever
   `latest` resolves to on the day the audit runs):
   ```sh
   npx --yes -p @barney-media/crap-typescript@0.5.1 crap-typescript \
     --format json --test-runner auto <scope> > <report-dir>/crap_typescript.json
   ```
   Exit code `2` means "CRAP threshold exceeded" (the package's *own* 6.0
   default gate, unrelated to this skill's floor/gates) — not a failure of
   the run; still read `<report-dir>/crap_typescript.json`, it's valid. Exit code
   `1` is a real failure (bad args, IO, parse error) — fail loudly per step
   3. See "TypeScript path" below for the fallback if the package can't run
   at all.

5. **Score.** Feed the captured JSON to the tested pure core — same
   `score()` either way:
   ```sh
   python3 ~/.agents/skills/crap-audit/audit.py <report-dir>/radon.json coverage.json          # Python
   python3 ~/.agents/skills/crap-audit/audit.py --ts <report-dir>/crap_typescript.json         # TypeScript
   ```
   `audit.py`'s `main()` prints the whole `score()` result as one JSON
   object — `findings` (bucket ≥ floor), `under_floor` (`count` + a small
   `sample`), `gates` (`classic`, `above_current_max`), `ranking` (every
   row, sorted) — nothing further to call.

6. **Write the deliverables and render the report — the default output.**
   This audit touches no code: it's a report, not a fix. Write to step 4's
   `<report-dir>`:

   - **`findings.jsonl`** — one line per finding (CRAP ≥ floor), the
     `score()` result's `findings` list verbatim, each row already carrying
     the required `bucket`/`file`/`line`/`category`/`summary`/`failure`
     fields plus `extra.{complexity,statement_coverage,branch_coverage,
     coverage,crap,recommendation}` — `recommendation` is `{action:
     "write tests"|"refactor", projected_crap}`, the CRAP the function
     would have at full coverage (coverage's penalty term vanishes at
     `cov=1`, so this is just `complexity`); `action` is `"write tests"`
     when that projection clears the classic gate, `"refactor"` when
     complexity alone already meets or exceeds it. On the TypeScript path the tool reports only the
     lower of the two axes, so **the unmeasured one is `null` here** —
     never the synthetic `100.0` `normalize_ts` uses internally to keep
     `min()` honest. Read `extra.coverage` for the effective figure.
   - **`ranking.jsonl`** — the full-ranking asset: every scored function,
     `score()`'s `ranking` list, one line each, sorted by CRAP descending.
     This is the calibration asset — what a repo re-scores against if it
     adopts a different gate later. Not filtered by the floor. Carries the
     same null convention as `findings.jsonl`: on a TypeScript row, the
     unmeasured axis is `null` here too, not the synthetic `100.0`
     `normalize_ts` uses internally to keep `min()` honest — `score()`
     nulls it once, in `ranking`, before deriving `findings` from it. A TS
     row also carries `coverage_axis` (`stmt`, `branch`, or `both`) naming
     which axis was really measured; Python rows have no `coverage_axis`
     and both their axes are always measured.
   - **`report.html`** — a grouped visual-teach summary, following
     `~/.agents/skills/all-audits/harness/findings-schema.md` (the shared
     JSONL/summary contract) and
     `~/.agents/skills/all-audits/harness/HTML-REPORT.md` (asset delivery —
     copy `base/`, `components/callout`, `components/chip` next to the
     report and link relatively; `<!doctype html>` on line 1; no
     `type="module"`).

     - **Header** — `vt-kicker` "crap-audit", `<h1>` repo name, `vt-lede`
       one-line verdict naming how many functions were scored, `vt-metabar`:
       `"F findings (C critical · H hotspot)"`. A function under the floor
       is not actionable (`findings-schema.md`, *Actionable only*).
     - **What to fix first**, right after the lede — the top offenders
       (findings sorted by CRAP descending, same order as `ranking.jsonl`;
       5-10 is plenty) each as one line built from
       `extra.recommendation`: **`low-coverage`/write-tests** — `"write
       tests for <name> — full coverage drops CRAP from <crap> to
       <projected_crap>"`; **`high-complexity`/refactor** — `"refactor
       <name> — even full coverage leaves CRAP at <projected_crap>, above
       the gate"` (or "below the gate" if `projected_crap < gates.classic` —
       a refactor recommendation with `projected_crap` under the classic
       gate still means shrinking complexity, just not urgently). This is
       the action list; the grouped overview and standouts below it are the
       supporting detail, not the other way around.
     - **Gate values, named explicitly in the lede or a `vt-callout`** —
       both `gates.classic` (30, the fixed Uncle Bob gate) and
       `gates.above_current_max` (the smallest integer strictly above this
       run's worst score, i.e. a gate the repo could adopt today with zero
       existing failures). Naming both is a hard requirement, not a nice
       detail — this is the "adopt a CI gate" decision the report exists to
       inform.
     - **Grouped overview** — findings by bucket then category
       (`critical`/`hotspot` × `low-coverage`/`high-complexity`) with
       counts, plus a per-file roll-up if the repo is large.
     - **Standouts** — a `vt-callout` naming the handful of highest-CRAP
       functions by `file:line`, not every finding.
     - **Under-floor, expandable and sampled, never dumped in full** — show
       `under_floor.sample` (already capped by `score()`) behind a
       `<details>`/expandable section, with no count. A repo
       can have hundreds of clean functions; don't list them.
     - **Full record** — one line pointing at `findings.jsonl` and one at
       `ranking.jsonl`, both beside the report.

   Then open the report as `~/.agents/skills/all-audits/harness/HTML-REPORT.md`
   says and print its absolute path — unless invoked from inside an `all-audits` sweep, which instead
   names a manifest path in its prompt to write to (see
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md#the-manifest`)
   and says not to open anything.

## Plain Node path (`node --test`, no vitest/jest)

A JavaScript repo whose tests run on `node --test` (no vitest, no jest) has no
`crap-typescript` runner. Never write your own coverage hook; use the shipped,
tested one. It needs Node 22.15+ (`module.registerHooks`) and fails with a
message saying so on an older Node.

- `node-coverage-hook.cjs` instruments the listed source files through
  `istanbul-lib-instrument` as Node loads them and dumps Istanbul counters per
  process. It takes `esModules` from the format Node resolved
  (`result.format === 'module'`), never the extension: an ES module saved as
  `.js` is a module. It fails the import loudly, naming the file, on an
  instrument error, a missing variable or a listed file that does not exist.
- `capped-run.sh <cap> -- <cmd>` runs the suite in a memory-capped systemd
  unit with no swap, so a runaway suite is an OOM kill of its own unit, not a
  dead VM. It passes `PATH`, `HOME`, `NODE_OPTIONS` and `CRAP_*` through to the
  unit and refuses to run uncapped when `systemd-run` is absent: do not fall
  back to an uncapped run.
- `merge-hits.cjs <hits-dir>` sums the per-process dumps into one
  `coverage-final.json` on stdout, and exits non-zero when there are none.

1. Install `istanbul-lib-instrument` into a scratch tools dir (not the repo).
   Write the in-scope source files, repo-root-relative, one per line, to a
   list file.
2. Export `CRAP_TOOLS` (that dir), `CRAP_ROOT` (repo root), `CRAP_FILES` (the
   list), `CRAP_HITS` (an empty scratch dir) and
   `NODE_OPTIONS="--require $HOME/.agents/skills/crap-audit/node-coverage-hook.cjs"`.
3. Run the suite capped, with a low `--test-concurrency` (the cap is per unit,
   so concurrent files share it):
   `bash ~/.agents/skills/crap-audit/capped-run.sh 6G -- node --test <files>`.
   **This run is instrumented, so its durations are not timings.** Inside a
   sweep, wrap it in `python3 ~/.agents/skills/performance/audit.py --record
   .scratch/crap-audit --sweep <manifest path> -- <that command>`: the stamp
   records `instrumented` (the hook is in `NODE_OPTIONS`), and `performance`
   reports its test-cost lens not run for it, so a slow
   `sudokupad-sync.user.js` under the hook is never ranked as a slow test. A
   timing of such a repo comes from `performance` outside a sweep
   (`performance/SKILL.md`); crap-audit keeps instrumenting every listed file.
4. `node ~/.agents/skills/crap-audit/merge-hits.cjs "$CRAP_HITS" >
   <report-dir>/coverage-final.json`, then feed that to the Istanbul fallback
   join under "TypeScript path" below.

## TypeScript path

`@barney-media/crap-typescript-core`'s coverage rule was verified against
this skill's `coverage = min(statement%, branch%) / 100` by reading the
published package's source (`coverageNormalization.js`): its
`combineCoverageMetrics` takes `Math.min(...measuredPercents)` over
statement and branch, same rule, and its `crapScore.js` computes
`complexity² × (1 − coverage)³ + complexity`, the same formula. **Verdict:
matches — no fallback needed for the arithmetic.** The one real gap is
shape, not math: the CLI's `--format json` report exposes only the
already-combined `cov`/`covKind` per method (which axis was lower), never
both raw percentages — `normalize_ts` (`~/.agents/skills/crap-audit/audit.py`) fills the
non-dominant axis with `100.0` (can't be the minimum), so the unmodified `score()`
still reproduces the package's own `crap` value
exactly. See `~/.agents/skills/crap-audit/fixtures/ts_sample_project/answer-key.md` for the
full worked verification, including both `covKind: "N/A"` cases (missing
coverage data vs. structural_na).

**Fallback**, only if the package itself can't run against a repo (parse
failure, unsupported config): ESLint's `complexity` rule at `max: 0` with
`--format json` for per-function complexity (the rule always computes the
real value; `max: 0` forces every function into the report, and the number
is embedded in the message string), plus a hand-rolled spatial join of
Istanbul's `coverage-final.json` (`fnMap` for function ranges,
`statementMap`/`s` and `branchMap`/`b` for per-function statement/branch
coverage — Istanbul does not provide this join itself) — worked in full,
including the exact Vitest/Jest commands and known gaps (arrow-function
`fnMap` attribution, TS source-map coordinate space, `v8`/`istanbul`
provider non-equivalence), in the note at
`git show 2bb412b:docs/research/crap-ts-tooling.md`
(`research/crap-ts-tooling` branch).

## Verify against the fixtures

**Python** — `~/.agents/skills/crap-audit/fixtures/sample_project/` (`radon.json` +
`coverage.json`, real captured tool output) plus
`~/.agents/skills/crap-audit/fixtures/sample_project/answer-key.md` (the worked-by-hand CRAP arithmetic) is
the acceptance fixture: `inner` at 32.244 (`critical`), `uncovered_fn` at
20.0 (`hotspot`), three functions under the floor (`entirely_uncovered`,
`outer`, `branchless_fn`), gates `classic=30` / `above_current_max=33`.

**TypeScript** — `~/.agents/skills/crap-audit/fixtures/ts_sample_project/`
(`crap_typescript.json`, real captured `crap-typescript` `--format json`
output, plus the small Vitest project it was captured from) and
`~/.agents/skills/crap-audit/fixtures/ts_sample_project/answer-key.md`: `inner` (nested,
radon-closures-equivalent) at 24.432 and `uncoveredFn` at 20.0, both
`hotspot`; `arrowFn` (the arrow-function attribution case) at 2.0, under
floor along with `entirelyUncovered`/`outer`/`branchlessFn`; gates
`classic=30` / `above_current_max=25`.

Running this skill's steps 5–6 directly against either fixture's captured
JSON (skipping the test-run/tool-run steps, since it's already captured)
should reproduce its table exactly — `~/.agents/skills/crap-audit/audit_test.py` already
asserts this programmatically for both scoring paths; this skill's own dry
run confirms the report-writing step reproduces the same numbers end to
end.
