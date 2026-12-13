# Diff-scoped mutation on Python: cosmic-ray against mutmut (#2437)

2026-12-12, 32-core WSL box, Python 3.12, mutmut 3.10, cosmic-ray (uv.lock).
One real diff: `implement-spec/contradictions.py` in `851b8621` against its
parent (a new `comment()` and a changed `main()`), test
`implement-spec/contradictions_test.py` (19 tests).

**Pick: cosmic-ray with `cr-filter-git`.** One run of each, not repeated.

| Route | Time | Result |
|---|---|---|
| cosmic-ray `init`, `baseline`, `cr-filter-git`, `exec`, serial | 16.5 s | 144 mutants, 110 filtered out, 34 run: 26 killed, 8 survived |
| mutmut, `source_paths=implement-spec/`, 2 workers | 30 s | aborted: "tests import the source under a different module path than mutmut sees" |
| mutmut run from inside `implement-spec/`, `source_paths=contradictions.py`, 2 workers | 6 s | exit 0, all 89 mutants of `comment` and `main` reported `no tests` |

The mutmut routes are narrowed to the changed functions by glob
(`contradictions.x_comment__*`, `contradictions.x_main__*`).

- mutmut's `no tests` is false here: both functions are tested, through a
  subprocess. Its stats record only in-process calls, so it exits 0 and calls
  covered code uncovered. The older abort on subprocess tests is in
  `2026-09-20-mutmut-against-this-repo.md`.
- Its module keys come from file paths, and this repo's directories are
  hyphenated and imported through `sys.path` inserts, so only the
  run-from-inside-the-directory trick gets as far as judging.
- cosmic-ray mutates the file in place and runs any command, so subprocess
  tests work. The price: the runner must use a throwaway worktree, and it must
  run the test unmutated first, since any non-zero exit reads as `killed`.
- cosmic-ray narrows to changed lines, mutmut only to changed functions.
