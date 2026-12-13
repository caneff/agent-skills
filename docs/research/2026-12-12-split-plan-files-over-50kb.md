# Plan: splitting the files over 50 KB (#2435)

Measured 2026-12-12 with `git ls-files -z | xargs -0 du -b | sort -n`, above
50 KB (51,200 bytes). Dropped as exempt under #2430 or not a capped kind:
`mermaid.min.js`, `katex.min.js`, lockfiles, images, `.json`/`.jsonl`, the
`coverage.sqlite` fixture, `docs/research/` notes and
`docs/agents/friction-log.md`. 17 files remain.

One split ticket per source file, its test in the same ticket. The seams are in
each ticket's body.

| Ticket | Files over 50 KB | Same ticket, under 50 KB |
| --- | --- | --- |
| #2523 | `implement_dispatch.rs` (bin), `tests/implement_dispatch.rs` | |
| #2524 | `merge_cleanup.rs` (bin), `tests/merge_cleanup.rs` | |
| #2525 | `drain/drain.py`, `drain/drain_test.py` | |
| #2526 | `all-audits/driver.py`, `all-audits/driver_test.py` | |
| #2527 | `multi-axis-code-review/review_ledger.py` | |
| #2528 | `implement-spec/loop_test.py` | `loop.py` |
| #2529 | `implement-spec/frontier_test.py` | `frontier.py` |
| #2530 | `implement-spec/runfile_test.py` | `runfile.py` |
| #2531 | `implement/SKILL.md` | |
| #2532 | `multi-axis-code-review/SKILL.md` | |
| #2533 | `worker-stop-alert.test.sh` | `worker-stop-alert.sh` |
| #2534 | `block-dangerous-git.test.sh` | `block-dangerous-git.sh` |
| #2535 | `flow/bin/job-run.test.sh` | `job-run` |

Files from 20 to 50 KB with no ticket here are held at no growth by #2430 and
leave the exception list one at a time through the ratchet ticket.

## Readers a split can silently blind

A move can leave these green while they cover nothing. Each affected ticket
names its own.

- `tests/spec_1730_e2e_test.py` `NAMED_CALLERS`: a fixed list of Python paths.
- `flow/lane/tests/implement_dispatch.rs`: asserts calls are absent from the
  text of `src/bin/implement_dispatch.rs`.
- `tests/audit_harness_e2e_test.py`: asserts a name is absent from
  `all-audits/driver.py`.
- `flow/claude/hooks/worker-stop-alert.sh`: calls `drain.live_job` and only logs
  when the import or call fails.
