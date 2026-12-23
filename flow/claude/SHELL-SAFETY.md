# Shell safety (read before a search you will assert from, or a process kill)

The teaching hook `hooks/teach.sh` shows the kill section on a
session's first process search; `CLAUDE.md` no longer points here (#1413).
`hooks/flag-masked-exit.sh` denies the slip that this file's § Reading a gate
exit status describes, on every call it sees (#2135, #2628).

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

A kill gets its own Bash call and nothing else. The footgun guard
refuses `pkill -f`, and `pgrep -f` in a call that also kills. Never
`pgrep -f` in a command line that names the target anywhere else — a
heredoc writing the script, or a relaunch after the kill, both match
(exit 143/144 when your shell is then killed). Default: kill by PID from
a separate `ps -eo pid,args --no-headers | grep '[p]attern'` listing.
Bracketing (`'zb[.]py hunt'`) only stops the pattern matching itself —
second line of defence, not the rule. Why: the kill takes out the shell
running the rest of the step. When the shell dies mid-compound-command
the later steps never ran: a file you "just wrote" may still hold its
old contents, so re-read it before debugging what it does.

When Chris says stop, report it stopped only after the process table on both
the WSL and the Windows side (`ps`, and `tasklist.exe` / `Get-Process` via
interop) shows the job, every child it launched and anything it put on his
screen gone. Why: killing the launcher shell leaves the real process, its
windows and its lock running.

## Editing

Prefer a surgical edit over rewriting the whole file when the result is the
same. Why: a whole-file rewrite costs output tokens and time, and can drop
a line nobody meant to touch.

## Reading a gate exit status

A pipe or a trailing command replaces a gate's exit status with its own. `bash
tests/all.sh 2>&1 | tail -15; uptime` exits with `uptime`'s 0 when the seam
failed, and a background task reports it green (2026-11-14 spec-1730,
2026-11-29 spec-2010). `job-run`'s own `pipefail` does not reach a pipe in the
outer shell.

- **A pipe into tail, head, grep, tee and the like:** run under `set -o
  pipefail`, or read `${PIPESTATUS[0]}` in the same call.
- **A trailing command:** chain with `&&`, or capture `rc=$?` before anything
  else runs and exit with it. To keep the output and the status apart, write
  it to a file in one step, `bash tests/all.sh > out.log 2>&1; rc=$?`, then
  `tail out.log; exit $rc`.
- **Already read through a pipe:** the run's own record
  (`~/.cache/test-runs/runs.jsonl`, its `status`) is the check.

The hook denies a masked status on the seam, `job-run`, `pr_settle.py`,
`pre-report-gate.sh`,
`fix-check.sh`, `run-narrowed.mjs`, `pytest`, `vitest`, `jest`, a `*.test.sh`
suite, and
`npm|pnpm|yarn test`, `cargo|go|pants test`, `just|make test|check|check-full`.
It reads the call's text only: a `for` loop over suites, or a gate behind a
`$VAR` command, is not seen. It is silent when the call sets `pipefail` or
`errexit`, or reads `$?` or `PIPESTATUS`. The quoted script of `bash -c` is
read the same way, except that reading `$?` there saves nothing unless the
script ends by exiting a saved variable, or `exit $?` straight after the gate; a pipe under
`job-run -- bash -c` is not denied, since `job-run` runs that shell with `pipefail`.

`job-run`'s own reads (`--help`, `--list`, `--stop`, ...) are not gates, and
neither is `--status` against a trailing command, `head` or `tail`: it prints
its state on line 1 (`finished <name> rc=<n> ...`, `alive <name> ...`) and exits
0 or 10, never with the job's code. A `grep` or `cut` after it can drop that
line, and `--wait`, which exits with the job's code, stays a gate (#3091).

`flow/bin/wsl-interop-repoint.sh` (the `BASH_ENV` script) sets `pipefail` in a
Claude Code Bash call, so a gate piped into `tail` keeps its status there. The
hook passes such a pipe because `FLAG_MASKED_EXIT_TRUST_BASH_ENV=1` is set in
`flow/claude/settings.json` `env` (Chris, 2026-12-23). The cost, counted over
2.3 days after the landing against the three days before
(`docs/research/2026-12-23-pipefail-exit-status-count.md`): exit 141 went from
0 to 61 results (a producer killed by SIGPIPE, `big-output | head`), and a
pipe's last statement exiting 1 went from 13 to about 279 (`grep x file | head`
with no match now exits 1, where it used to exit 0). Chris ruled both
acceptable. A trailing command is denied either way, and so is a masked gate in
a quoted `bash -c` or `sh -c` script. `agy` reads no `flow/claude/settings.json`,
so it keeps denying the pipe. Only a shell that is no script and no terminal gets the option
(`$0` is `bash`, as in the tool's `/bin/bash -c`): a hook or a script run by
path has its own name there, and its `cmd | grep -q x` on text over a pipe's
64 KB must not read a SIGPIPE as "no match".
