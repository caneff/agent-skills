# The name-slice-ask.test.sh full-seam red (#2488)

The backstop read `flow/claude/hooks/name-slice-ask.test.sh` red at
`903581e50e468cdeafb931065ff2bb80e6138f41`. It is already fixed on `main`; no
code change was needed.

- **Failing line at that sha** (rerun in a detached worktree, 2026-12-13):
  `FAIL: disableAgentView is not true`, `rc: 0 out: false`. Every other case in
  the suite passed there.
- **Cause:** `f4a894d2` (`chore(flow): auto-backup live settings`) recorded
  `"disableAgentView": false` in `flow/claude/settings.json`, undoing #2402.
- **Fix:** `03d698b4` (`flow: turn the agent view off again`) set it back to
  `true`. The suite passes on `080b455e`.

The suite's assertion on the repo's `settings.json` is what catches the next
flip. Nothing stops an auto-backup from recording one first.
