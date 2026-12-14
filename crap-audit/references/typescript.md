# TypeScript path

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
