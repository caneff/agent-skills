# Shell safety (read before a search you will assert from, or a process kill)

The teaching hook `hooks/teach-process-kill.sh` shows the kill section on a
session's first process search; `CLAUDE.md` no longer points here (#1413).
`hooks/flag-masked-exit.sh` flags the exit-status slip in § Reading a gate's
exit status on every call it sees (#2135).

## Searching

- `rg`, not `grep -r`. It skips gitignored *and* dotted paths by default, so
  a zero-hit result is not evidence of absence — re-run with `-uu` before
  asserting a thing does not exist. `.agents/skills` ignores installed skill
  dirs (its `.gitignore` names them), `twitch-rules-scroller` ignores
  `e2e-artifacts/`, and `<repo>/.github/` is dotted everywhere.
- `head`/`tail` are for looking, not measuring — `wc -l`/`grep -c` before
  treating file contents as a premise. Why: a truncated view reads as the
  whole file.

## Killing a process

A kill gets its own Bash call and nothing else. Never `pkill -f`/`pgrep -f`
in a command line that names the target anywhere else — a heredoc writing the
script, or a relaunch after the kill, both match and kill your shell (exit
143/144). Default: kill by PID from a separate
`ps -eo pid,args --no-headers | grep '[p]attern'` listing. Bracketing
(`'zb[.]py hunt'`) only stops the pattern matching itself — second line of
defence, not the rule. Why: the kill takes out the shell running the rest
of the step. When the shell dies mid-compound-command the later
steps never ran: a file you "just wrote" may still hold its old contents, so
re-read it before debugging what it does.

When Chris says stop, report it stopped only after the process table on both
the WSL and the Windows side (`ps`, and `tasklist.exe` / `Get-Process` via
interop) shows the job, every child it launched and anything it put on his
screen gone. Why: killing the launcher shell leaves the real process, its
windows and its lock running.

## Editing

Prefer a surgical edit over rewriting the whole file when the result is the
same. Why: a whole-file rewrite costs output tokens and time, and can drop
a line nobody meant to touch.

## Reading a gate's exit status

A pipe or a trailing command replaces a gate's exit status with its own. `bash
tests/all.sh 2>&1 | tail -15; uptime` exits with `uptime`'s 0 when the seam
failed, and a background task reports it green (2026-11-14 spec-1730,
2026-11-29 spec-2010). `job-run`'s own `pipefail` does not reach a pipe in the
outer shell. Redirect the output to a file and read it apart, run under `set -o
pipefail`, or capture `rc=$?` before anything else runs. A run's own record
(`~/.cache/test-runs/runs.jsonl`, its `status`) is the check when the exit was
read through a pipe anyway. The hook covers the seam, `job-run`, `pr_settle.py`,
`pre-report-gate.sh`, `fix-check.sh` and the common test runners.
