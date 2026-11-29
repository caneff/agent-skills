# performance, run once by hand on this repo (#2079)

Run at `51b6ad76` plus this slice's edits. The repo's full suite is not one
pytest run (`audit.py` module names collide across skills), so the test-cost
lens ran on the one directory pair that collects together: `all-audits/harness`
and `performance`. 57 tests, 6.27 s, under `crap-audit/capped-run.sh 6G` (peak
memory 256 K). Load before: 5.81; passed to the audit: 6.0; limit 24.

```sh
python3 performance/audit.py --check-load
python3 performance/audit.py --run . \
  --junit .scratch/performance/junit.xml --load 6
```

The #2012 review replaced `--junit` and `--load` with `--recording <dir>`,
which reads the load `--record` stamped beside the JUnit file: a recording
with no load is refused, never given one by hand.

Exit 0. Pass one gave 6 rows, all `unsure`: 1 `slow-test`, 1 `slow-suite`
(both at the default floors), and 4 pattern rows (the first run gave a fifth,
a false positive, fixed below).

## Judgment

- `slow-test`
  `pagelib_test.py::test_check_mermaid_fails_a_block_that_never_rendered`,
  2.65 s: **fix**. It waits out `timeout=2` for a bridge the test never
  starts. Passing `timeout=0.1` keeps the assertion (nothing rendered is a
  failure) and drops ~2.5 s.
- `slow-suite` `all-audits/harness/pagelib_test.py`, 5.90 s: **keep**. The
  four other slow tests start a real subprocess on purpose (the CLI exit
  code); only the one above is wait time.
- `spawn-in-loop` `common/fixture_identity.py:55`: **keep**. Two `git config`
  calls, a fixed pair.
- `spawn-in-loop` `skills-safe-update/scripts/upstream.py:154`,
  `tests/check-ruff.py:104`: **keep**. Two to a handful of items (a fixed tool
  list); read, not timed.
- `quadratic-loop` `implement/stale_refs.py:207`: **keep**. `searches` gets
  one more entry at most, so the inner loop is 1 or 2 passes.

## What this showed about the audit

- The load rule and the cap held: a refusal path exists before any timing, and
  the run was one process under the cap.
- The junit classname `all-audits.harness.pagelib_test` resolved to the real
  path through the tracked-file set, not a dotted guess.
- One false positive in the pattern lens on the first run:
  `flow/ccstatusline-table/helpers/codex-usage.py:155` parsed `line`, which a
  `while` loop rebinds (`line, buf = buf.split(...)`), and the audit read the
  parse as loop-invariant. Fixed in the same PR: a `while` loop's variant names
  are everything its body rebinds, with a test.
- `sole_covers` is `null` on every row here: a junit file has no per-test
  coverage map. Since the #2012 review, crap-audit's run records coverage.py
  per-test contexts and the row names what a slow test alone ran; without
  them the row says `sole coverage: not determined (<why>)`.
