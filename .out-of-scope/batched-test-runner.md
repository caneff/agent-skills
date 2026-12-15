# One pytest process for the whole seam

`tests/all.sh` keeps running each `*_test.py` file as its own
`uv run --locked pytest <file>` process.

## Why this is out of scope

A Gemini fresh-eyes review on 2026-12-15 proposed a single pytest run, plus
pruning the tests that pin prose. Measured the same day:

- **Startup cost.** A trivial test file starts in a median of 0.17 s. Across
  257 files at the linked-worktree cap of 4 jobs, that is about 11 s of a
  414 s full run, and about 9 s of a 349 s median narrowed run. The clock is
  set by the slowest suites (`flow/lane` cargo at 63 s,
  `mutation-audit/diff_mode_test.py` at 58 s), not by startup.
- **Batching saved nothing.** 17 files took 24.9 s in one process and 24.0 s
  run separately.
- **Batching breaks things.** Four test basenames are duplicated across
  directories, so collection fails. `--import-mode=importlib` breaks the
  conftests, and 21 test files load their own directory's `audit.py` with a
  bare `import audit`, which would collide in `sys.modules`.
- **Labels, CPU budgets, narrowed selection and the zero-tests-is-red rule
  (#1494) all work per file.**
- **Prose pinning is already gated.** `test-audit/audit.py --prose-gate .`
  flags none of 378 files. Wording tests were removed in #1414.

Revisit if suite startup grows to a measured share of seam time, or if the
duplicate basenames are gone for some other reason.

## Prior requests

- #2892 — "Reevaluate tests/all.sh subprocess-per-file runner and 10k-LOC meta-CI" (closed 2026-12-15, Chris)
