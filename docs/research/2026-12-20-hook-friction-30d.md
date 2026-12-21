# Hook friction, 2026-11-20 to 2026-12-20

From `python3 flow/harness_cost.py --since 2026-11-20` run 2026-12-20 (all Claude Code transcripts). "blocks" counts PreToolUse refusals; a hook that only teaches or warns shows `-`, because the report cannot count a hook that does not refuse. `flow/claude/settings.json` registers 24 hook commands; `flow/claude/hooks/` holds 71 distinct file stems, tests and libraries included.

| hook | blocks | commits (fix) |
|---|---|---|
| flag-masked-exit.sh | 597 | 4 (0) |
| block-dangerous-git.sh | 490 | 16 (2) |
| block-footguns.sh | 352 | 16 (2) |
| wrap-background-jobs.sh | 51 | 10 (0) |
| name-slice-ask.sh | 0 | 6 (1) |

Top refusal reasons (about 1,490 blocks in 30 days, each a retry turn):

- block-dangerous-git: 329 × "pushes, and this guard cannot tell where to (a cd or pushd in the command)"; 21 stash from a linked worktree; 20 `git branch -D`; 19 forced worktree removal after a cd; 9 discard under `.`.
- block-footguns: 323 × "runs rg with no path"; 19 backtick substitution; 3 permission-skipping flag; 3 `pkill -f`; 1 unpaced watch.
- flag-masked-exit: 146 × `pytest` piped into `tail`; 119 `job-run` followed by a trailing command; 59 `job-run` into `head`; 46 a gate into `tail`; 38 `job-run` into `tail`.
- wrap-background-jobs: 29 × witness-check backgrounded; 22 polling script wrapped.

The two largest reasons (329 and 323) are the guard refusing what it cannot parse, not a caught failure.
