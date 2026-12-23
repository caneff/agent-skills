# Exit statuses after `pipefail` in the Bash call (#3120)

Chris ruled on 2026-12-23 to turn on `FLAG_MASKED_EXIT_TRUST_BASH_ENV` and keep
`pipefail` in `flow/bin/wsl-interop-repoint.sh` (C1 of #3091). The count is a
record, not a condition.

## Count

#3091 landed as bb043c97 at 2026-12-21T03:57:19Z. Counts were taken 2026-12-23
at about 11:16Z, so the "after" window is 2.3 days, not three (it would close
2026-12-24T03:57Z); the "before" window is the three days ahead of the landing.

| | Before (19,410 results) | After (7,919 results) |
|---|---|---|
| Exit 141 | 0 | 61 |
| Exit 1, last statement of the call holds a pipe | 13 | about 279 |
| Denied by the hook for a pipe alone | 216 | 95 |

Of the exit-141 and exit-1 calls after the landing, 6 were followed within three
Bash calls by a similar command (`difflib` ratio over 0.8).

## Method

Every Bash tool result in `~/.claude/projects/**/*.jsonl`, each counted once by
`tool_use_id`; exit code read from the result's `Exit code <n>` prefix. The
exit-1 row keeps calls whose last statement holds a pipe. The hook-denial row
counts hook denials whose reason is the pipe alone. The figures come from the
triage count in the #3120 brief.

A quick cross-check in this run counted every tool result starting `Exit code
141`, not only Bash results, up to 2026-12-23T11:43Z: 56 after, 8 before. It
disagrees with the table (61 after, 0 before) and was not reconciled: it used
a different filter and window end, and nobody ran the two side by side. Both
agree that exit 141 is rare before the landing and common after it. The table
is the triage count Chris ruled on; the ruling does not depend on the exact
figure.

## Reading

`pipefail` makes a pipe's status the failing stage's: a producer killed by
SIGPIPE (`big-output | head`) exits 141, and `grep x file | head` with no match
exits 1. Chris ruled both costs acceptable.
