# all-audits under `--permission-mode auto`: live check (2026-12-07)

The #2338 live check: no audit in a short sweep stalled or was denied a tool
call.

## Run

`driver.py sweep --short` from the `implement-2338` branch, before its merge, on
a fresh clone of `caneff/sudoku-kit` at 5d48667, with `SWEEP_JOBS=1` and
`XDG_CACHE_HOME` and `XDG_DATA_HOME` pointed at a scratch directory. Exit 0.

| Session | Tool calls | Tool errors | Permission denials | Findings (suppressed) |
| --- | --- | --- | --- | --- |
| ponytail-audit | 51 | 0 | 0 | 4 (4) |
| thermo-nuclear-code-quality-review | 41 | 1 | 0 | 6 (3) |
| improve-codebase-architecture | 34 | 0 | 0 | 3 (0) |
| synthesis pass | 1 | 0 | 0 | |

A denial in `-p` mode does not stall: the call returns an error and the audit
carries on, so an exit of 0 alone would not show one. The counts come from the
four session transcripts, reading every tool result marked as an error. The one
error was the `block-footguns.sh` hook refusing an `rg` with no path, which is a
hook and not the permission mode.

## Not covered

- Only the three `--short` audits ran. The audits that run a repo's tests or
  mutate code (crap, mutation, performance, test-audit) have not been run under
  `auto`.
- Two audits could not render their Mermaid diagrams: Playwright found no
  browser. The likely cause is the scratch `XDG_CACHE_HOME`, which hides the
  installed browsers; this was not confirmed.
