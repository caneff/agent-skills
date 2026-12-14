---
name: mutation-audit
description: Point at ONE module (or, by explicit ask, every tested module in the repo) to learn which of its tests pass without actually catching a bug — run mutmut (Python) or StrykerJS (.mjs/.js), scrape the survivors, emit test-audit findings; or check ONE diff against its covering test (single-diff witness mode), or mutate only a branch's changed lines. Opt-in, never in the default sweep.
disable-model-invocation: true
argument-hint: "<target-module.py|.mjs|.js> | --all | --diff <base> | --patch <file> --test <command>"
---

Run mutmut (a `.py` target) or StrykerJS (a `.mjs`/`.js` target, § JavaScript
targets) against one target module and report which mutants survive. A
surviving mutant means one of two things: a test runs that line but doesn't
assert hard enough to notice the behavior changed (`rewrite`), or no test
reaches that line at all (`no-coverage`). mutmut runs every mutant against
the whole suite whether or not a test covers the mutated line, so a survivor
is never proof of coverage. This is expensive (it
reruns the test suite once per mutant) and only meaningful pointed at a
single module you're actually worried about, so it is **never** part of
`all-audits`' default sweep — it runs only when asked for by name. It mutates a
whole repo only on the explicit ask in § Whole-repo mode, never as a fallback.

**Two passes**, mirroring `dead-code`. `audit.py` in this skill's directory
is pass one — mechanical: run mutmut, parse `mutmut results`' stable text
format into candidate rows. It reads the bucket straight off mutmut's status
— `survived` -> `rewrite`, `no tests` -> `no-coverage` — but never upgrades a
`rewrite` to `cut`, and never knows the real source line (`mutmut show
<mutant>` diffs the isolated mutant, not the real file, so the line comes
from reading the target module). Pass two below does that reading and
finalizes each row.

## Buckets

A survivor **with** a covering test gets a `test-audit` verdict — `rewrite`
or `cut` — ingestible by a later `test-audit` grill (see `test-audit/SKILL.md`
for the full definitions). A survivor with **no** covering test is
`no-coverage` — mutation-audit's own bucket, because there is no existing
test for `test-audit` to judge; the fix is to write one.

- **`rewrite`** — the default for a covered survivor. A test runs the
  mutated line but doesn't assert hard enough to catch the mutation. Give a
  concrete `before`/`after`: the test as it stands, and the added/changed
  assertion that would kill it.
- **`no-coverage`** — no test reaches the mutated line or branch at all: the
  survivor is a coverage hole, not a weak assertion. There is no covering
  test to edit, so it carries no `before`/`after`. Instead name the test to
  write and the concrete behavior it must exercise and assert. This is the
  sharper finding — a genuine gap, not a test that under-asserts.
- **`cut`** — only when the covering test is independently a Cut by
  `test-audit`'s own smells (assertion-free, tautological, mystery guest) —
  i.e. the fix isn't "assert harder," it's "this test proves nothing,
  remove it." Still name what a replacement test would need to assert; a
  Cut here is not "no test needed."

`category` is always `surviving-mutant`. `extra` carries
`{"mutant": "<module>.x_<func>__mutmut_<N>", "killed": false, "survived": true,
"killed_count": N, "survived_count": M}` — the mutant id plus the run's
overall tally, so a later grill can see how thoroughly the module was
covered without re-running mutmut.

## Run

1. **Resolve the target.** `$ARGUMENTS` is the target module. If it's
   given, skip to step 2.

   **No target — suggest, don't sweep.** Pass the repo root; the script walks
   it itself (`auditlib.walk_source`, which prunes `EXCLUDED_DIRS` and
   dot-dirs outside `KEPT_DOT_DIRS`):
   ```sh
   python3 ~/.agents/skills/mutation-audit/audit.py --suggest <root>
   ```
   This calls `suggest_candidates` — the tested pure seam: a module is a
   candidate when it's a plain module (not `__init__.py`, not a test file,
   not under a `fixtures/` dir) **and** a sibling test file exists for it
   (`test_<name>.py` or `<stem>_test.py` beside it, or under a root
   `tests/` dir: flat, or mirroring the module's path below `src/`, or below
   the repo root when it has no `src/` prefix; for a `.mjs`/`.js` module,
   `<stem>.test.mjs` or `<stem>.test.js`) — the tool needs a test suite to
   mutate against, so an untested module isn't a useful target. Print the
   suggestions and **stop** — ask which one to run. Never fall back to
   running mutmut over the whole repo unless the user asked for
   § Whole-repo mode; an empty suggestion list is a valid
   answer ("nothing here has a sibling test to mutate against"), not an
   error.

2. **Confirm the target is mutation-testable.** It must be a real `.py`
   (or `.mjs`/`.js`) file with a sibling test file (same rule as the
   suggester). A `.mjs`/`.js` target skips steps 3 and 4:
   § JavaScript targets. If it has no tests, the tool has nothing to run
   against — say so and stop.

3. **Scope mutmut to just the target.** mutmut 3.x reads `[tool.mutmut]`
   (pyproject.toml) or `[mutmut]` (setup.cfg) for `source_paths` — there is
   no CLI flag for it. Check for an existing section first:
   - Already scoped to the target (or a directory containing only it) →
     leave it alone.
   - Otherwise, write a temporary `setup.cfg` with
     `[mutmut]\nsource_paths=<target>` (or add a `[tool.mutmut]` table to
     `pyproject.toml` if one doesn't already exist) scoped to the single
     target module — never the whole repo. This is a transient audit
     artifact: remove what you added (and mutmut's own `mutants/` and
     `.mutmut-cache`) once the run finishes.

**Speed knobs.** `source_paths` (step 3, above) is the one big zero-risk
speed knob and it's already applied — mutate only the target module, never
the whole repo. Two other mutmut config keys sound like speed knobs but trade
away accuracy, so neither is set by default here:

- **`mutate_only_covered_lines`** (default `false`) skips lines
  `coverage.py` says no test reaches. Leave it **off**. Turning it on drops
  the `no-coverage` bucket entirely — there's nothing left to mislabel a
  no-coverage line as, mutmut just never mutates it. If a future fast,
  coverage-only mode gets offered, it must be explicit opt-in and say up
  front that it drops the no-coverage findings.
- **`max_stack_depth`** (default none) trims how deep mutmut looks for a
  killing test, which is faster but accuracy-risky: a mutant killed only by
  a test several stack frames down can get mislabeled `no-coverage` or
  `rewrite` — a false finding. It's an opt-in knob the user reaches for by
  name, never a default here.

Incremental caching (git change detection) is on by default — there's no
config key for it. When `all-audits` runs this per module, each module gets
its own disposable git worktree, so every run starts with a cold
`.mutmut-cache` — caching stays active but its cross-run benefit is limited
in that setup.

4. **Run mutmut, capture results.**
   ```sh
   python3 ~/.agents/skills/mutation-audit/audit.py --run <target-module.py>
   ```
   `--run`'s argument only labels its messages; the scope is step 3's config,
   so do step 3 first. It calls the pinned `mutmut run`, then
   `mutmut results --all true` (both from the skills repo's `.venv`, whose
   pytest runs the suite), and parses the text. **It exits 3 and prints
   `INCONCLUSIVE: <why>` to stderr — with no rows — when mutmut is not
   installed (the line names `uv sync`), when `mutmut run` or `results` fails
   or exceeds `MUTATION_AUDIT_TIMEOUT` seconds (default 3600), or when the
   results hold no mutant line at all.** Relay that line to the user as the
   result; an inconclusive run is not a clean run and never becomes "no
   findings". Inside a driver run (§ Whole-repo mode, and
   `driver.py mutation`) the report and manifest are still written, with the
   `inconclusive` key. Exit 0 with no rows means mutmut ran and every mutant died.
   Known blocker (`docs/research/2026-09-20-mutmut-against-this-repo.md`):
   mutmut 3.x aborts on a suite that runs the target as a subprocess, which
   is most CLI modules in this repo; expect INCONCLUSIVE there.
   Feeding a saved results file (`audit.py <file>` or stdin) applies the same
   no-mutant-line check.
   `parse_mutmut_results(text) -> list[dict]` is the tested seam
   (`~/.agents/skills/mutation-audit/fixtures/mutmut-results.txt` +
   `~/.agents/skills/mutation-audit/fixtures/answer-key.md` back it,
   mirroring `~/.agents/skills/dead-code/fixtures/`) — pure, no subprocess inside it, fed
   mutmut's captured text. It returns one row per mutant that isn't killed —
   a `survived` mutant as a `rewrite`, a `no tests` mutant as a `no-coverage`;
   killed mutants are counted into `killed_count` and dropped, they aren't
   findings. `main()` wraps it: reads a file argument or stdin, prints one
   JSON row per finding. `file` is a best-effort guess from the dotted module
   name and `line` is `null` — step 5 overwrites both.

5. **Pass two — read each row, finalize it.** Pass one already set `bucket`
   from mutmut's status; this pass fills the detail. For every row: run
   `~/.agents/skills/.venv/bin/mutmut show <mutant>` to see the diff (the
   specific operator/literal flip), then read the target module to find the
   real line the diff's `-` side matches. Fill `line` with the real number and
   rewrite `failure` to name the concrete mutation — never the placeholder
   pass one wrote. Then:
   - **`no-coverage`** — read the test file to confirm no test reaches the
     line. Leave `before`/`after` empty; name the test to write and what it
     must assert. "the `kind=='invalid'` branch at line 42 has no test — add
     one that renders an invalid `LinkView` and asserts the error row."
   - **`rewrite`** — read the covering test to see what it asserts. Set
     `before`/`after` to the test as it stands and the assertion that would
     kill the mutant. Upgrade to **`cut`** only when that test is
     independently a Cut by `test-audit`'s own smells (see Buckets above).

6. **Write the findings log and render the summary — the default
   deliverable.** See
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md` for the shared
   write-and-deliver step (the report folder, `findings.jsonl` +
   `report.html`, opening, and the final print) — every finalized row goes
   in the log. This audit touches no test —
   rewriting a weak assertion is a separate, opt-in step the user asks for by name.
   This skill's own bucket names and metabar:

   - **Log** — one JSONL line per surviving mutant. `bucket` is `rewrite`,
     `no-coverage`, or `cut`. `category` is always `surviving-mutant`.
     `extra.mutant`/`killed`/`survived` plus the run tally
     `killed_count`/`survived_count`/`no_coverage_count` carry the
     mutation-testing signal.
   - **Summary** — the verdict naming how many mutants ran, an `R rewrite ·
     NC no-coverage · C cut` metabar (a killed mutant is not actionable:
     `findings-schema.md`, *Actionable only*), findings grouped by bucket
     with counts. No
     per-mutant cards. Call out in a `vt-callout` the module's overall kill
     rate (`killed_count / (killed_count + survived_count +
     no_coverage_count)`) — the single number that says how trustworthy this
     module's suite is. Uncovered mutants belong in the denominator: a
     coverage hole is a caught-nothing line, not a free pass.

7. **Verify the cleanup.** Confirm every transient artifact from step 3 is
   actually gone: the `mutants/` directory, `.mutmut-cache`, and — if you
   added one — the `[mutmut]`/`[tool.mutmut]` config section (leave it alone
   if it pre-existed). Check with `test -e mutants` / `test -e .mutmut-cache`
   and `git status --porcelain` or `git diff` on `setup.cfg`/`pyproject.toml`,
   not by assuming the removal worked — a failed cleanup leaves
   mutation-testing state for the next run to trip over.

   For a JavaScript target the artifacts are `.stryker-tmp/` and `reports/`.
   A normal Stryker exit removes `.stryker-tmp/` itself and the report goes
   to a temp dir, so `test -e .stryker-tmp` is expected to fail; after an
   INCONCLUSIVE run it may not, and a `.stryker-tmp/` this run left (untracked,
   `git status --porcelain` shows it) is removed with `rm -r .stryker-tmp`.
   Never remove one that was already there before the run.

## Whole-repo mode

Only when the user explicitly asks for the whole repo (`--all`, "audit every
module"). It is a loop of the single-module flow above, one module at a time,
merged into one report; it is never one mutmut run with repo-wide
`source_paths`. Run it with the driver, which gives each module its own
disposable git worktree:

```sh
python3 ~/.agents/skills/all-audits/driver.py mutation <repo> --all
```

- **Candidates** are the `--suggest` list (`suggest_candidates`: modules with a
  sibling test), `.py` and `.mjs`/`.js` alike. Modules with no sibling test are
  reported as untested, not mutated.
- **No `MUTATION_MAX` cap.** The driver prints the module count and a worst-case
  time estimate before it starts (each module is at most two bounded commands
  of `MUTATION_AUDIT_TIMEOUT` seconds, `MUTATION_JOBS` modules at once).
- **Parallel.** `driver.py mutation`, with `--modules` or `--all`, runs up to
  `MUTATION_JOBS` modules at once (default 4), each in its own worktree with
  its own log. A value that is not a positive integer stops the run.
- **Workers per module.** `MUTATION_CONCURRENCY` (default 2) is passed to
  Stryker as `--concurrency` and to mutmut as `--max-children`; both default
  to the core count otherwise, which at `MUTATION_JOBS` 4 started about 124
  workers on the 32-core box. Keep `MUTATION_JOBS` × `MUTATION_CONCURRENCY`
  well under the core count (`flow/claude/MACHINE-LOAD.md`). A value that is
  not a positive integer stops the driver run (exit 2) before any module
  starts; a hand `audit.py --run` reports it INCONCLUSIVE.
- **One report.** `collection/mutation/index.html` lists every module with its
  killed/total, weak-assertion and no-coverage counts, linking each module's
  own report.
- **INCONCLUSIVE is per module, never clean.** A module whose `audit.py --run`
  exits 3 (the mutmut subprocess-suite blocker above, a tool not installed, a
  timeout) writes no finding rows. Its audit still writes the report and the
  manifest, adding `"inconclusive": "<why>"`; the driver keeps that as
  `inconclusive.txt` beside the module's report, the sub-index and the top
  index list the module as `INCONCLUSIVE: <why>`, and the module is not
  counted as killed or clean and not recorded as run. A measured module writes
  `findings.jsonl` (empty when nothing survived); a manifest with neither it
  nor the key is a FAILED module, never a clean one. In a hand
  run, list each INCONCLUSIVE module with its `<why>` in the merged report the
  same way.

## JavaScript targets

A `.mjs`/`.js` target runs StrykerJS's tap runner (`node --test` has no native
Stryker runner; stryker-js #5421 is open), from the skills repo's
`node_modules`, so the audited repo's `package.json` is never touched:

```sh
python3 ~/.agents/skills/mutation-audit/audit.py --run <target.mjs>
```

Run it from the repo root. `run_stryker` runs the installed `stryker run
<config> --testRunner tap --coverageAnalysis perTest --mutate <target>
--testFiles <target's sibling test> --reporters clear-text,json`; core and the
tap runner are pinned by the skills repo's `package.json`. It needs no
step 3 config. Three things it does for you, which a hand-run must repeat:

- **Only the target's own test file goes to `--testFiles`.** The tap runner's
  workers write `stryker-output-<pid>.json` into the shared sandbox root; a
  test that lists the repo root then sees false RuntimeErrors and false kills.
- **The JSON report goes to a temp dir**, through a config file passed by
  path (`stryker run` has no CLI flag for `jsonReporter.fileName`), so no
  `reports/` lands in the checkout. Stryker removes `.stryker-tmp/` itself.
- **It exits 3 with `INCONCLUSIVE: <why>`**, no rows, when Stryker is not
  installed (the line names `npm ci`), the sibling test file is missing,
  Stryker fails or exceeds `MUTATION_AUDIT_TIMEOUT` (its whole process group
  is killed), the report holds no judged mutant, or a mutant is
  `RuntimeError`/`Pending`. After an INCONCLUSIVE run, do step 7's cleanup: a
  killed or failed Stryker can leave `.stryker-tmp/` behind.

`parse_stryker_report(text) -> list[dict]` is the tested seam, backed by
`~/.agents/skills/mutation-audit/fixtures/js/` (a real run of `sample.mjs`,
`stryker-report.json` and its answer key in `fixtures/answer-key.md`). `Survived`
-> `rewrite`, `NoCoverage` -> `no-coverage`; `Killed` and `Timeout` are counted
into `killed_count` and dropped; `CompileError` and `Ignored` never ran and
are left out, as Stryker's own score leaves them. Unlike mutmut, the report
carries the real `line`, and `extra.mutant` is
`<file>:<line>:<mutator>#<id>`. Pass two (step 5) still reads the covering
test and fills `before`/`after`; use the report's `replacement` for the
concrete mutation. Steps 6 and 7 apply unchanged, minus the mutmut artifacts.

## Single-diff witness mode

The mutmut run above scores a whole module. To ask whether one test notices
one change — the witness check a correctness reviewer runs on each new test —
hand over the change as a patch and the command that runs its covering suite:

```sh
bash ~/.agents/skills/mutation-audit/witness.sh --patch <file> \
  --test '<covering test command>' [--worktree <path>] [--id <id>] \
  (--repo <repo> --ticket <n> | --no-ledger)
```

It applies the patch in a throwaway worktree of the tree's `HEAD` and runs the
command there, through `multi-axis-code-review/witness-check.sh`, so it gets
that script's worktree, Python-bytecode and `node_modules` setup, its cleanup
and its ledger row. Its last line is the answer:

- `outcome: red` — the test failed; the suite's own message is printed above
  it. Read it: a missing file or a denied path is not the assertion.
- `outcome: green` — the test passed with the patch applied: a hollow witness.
- `outcome: unknown` — the patch did not apply at `HEAD`, or the command never
  ran. Never read as either of the others.

Pass `--repo` and `--ticket` inside a review, so the row lands in the review
ledger (`--call-site` types it as a call-site mutation); `--no-ledger`
outside one. A mutation that is a string replacement, not a patch, and several mutations, go to
`witness-check.sh` directly (`--file --old --new`, one call each). The
command runs as `bash -c`, from the worktree's top level; it never edits the
reviewed checkout's tracked files. A linked `node_modules` is shared with it,
though, so a tool cache written there lands in the checkout
(`multi-axis-code-review/witness-setup.sh`'s header).

## Diff-scoped mode

`--diff <base>` mutates only the lines the branch changed and reports
survivors as information, never as a gate. Read
[`references/diff-mode.md`](references/diff-mode.md) and follow it; it also
says how this differs from single-diff witness mode.

## Verify against the fixture

`~/.agents/skills/mutation-audit/fixtures/sample.py` + `test_sample.py` is a real mutmut run
(not a hand-built guess), covering all three buckets: `is_adult` is tested at
and around its boundary (both mutants die), `clamp` is only tested in-range
(both boundary mutants `survived` → `rewrite`), and `scale` has no test at
all (its mutant is `no tests` → `no-coverage`).
`~/.agents/skills/mutation-audit/fixtures/mutmut-results.txt` has the captured
`mutmut results --all true` output;
`~/.agents/skills/mutation-audit/fixtures/answer-key.md` has the expected
pass-one candidate rows and the pass-two finalized findings.
Running this skill over `~/.agents/skills/mutation-audit/fixtures/sample.py` should reproduce that table.
`fixtures/js/` is the same three regimes for StrykerJS: `isAdult` killed,
`clamp` weakly tested, `scale` untested.
