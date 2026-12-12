# Instruction-count performance gates

The seam's time budget (`tests/time-budget.json`, checked by
`tests/check-time-budget.py`) judges wall time. It is not judged by
`perf stat` instruction counts or any other load-invariant measure.

## Why this is out of scope

The request cited seam runs that went slow or flaky under load on a shared
box. The time budget already handles that case: a run whose 1-minute load is
at or over `load_threshold` at its start or its end is `NOT JUDGED` and keeps
its verdict, and the nightly backstop counts nights in a row that were not
judged. No recorded failure is one the load threshold let through.

Instruction counts would need `perf` access on every box and in CI, would
miss time spent waiting (sleeps, subprocesses, I/O), which is where the long
suites spend much of their wall time, and would add a second budget to keep
re-measured.

The memory half of the same request is built: `flow/bin/job-run` runs every
job in its own `systemd-run --user --scope` with a memory cap (#2367).

## Prior requests

- #2358: "Evaluate .agent-seam.toml, test-count floor, and cgroup/perf gates" (part 3)
