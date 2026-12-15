# One compiled policy engine in place of settings rules and hooks

Claude Code's permission rules (`flow/claude/settings.json`) and the Bash hooks
under `flow/claude/hooks/` stay as they are, separate pieces. They are not
replaced by one Rust binary that parses each command once (`flow-guard`).

## Why this is out of scope

The case for it, from a Gemini fresh-eyes review on 2026-12-15, rested on
cost and fragility. Neither was measured. Measured on 2026-12-15:

- **Rules.** There are 64 `ask` rules, all `Bash(...)`, plus 59 `allow` and
  12 `deny`. The review's figure was about 150.
- **Hook time.** Nine PreToolUse hooks and three PostToolUse hooks fire on a
  Bash call. Timed on `ls -la`, median of 3 runs, they take 177 ms in
  total run one after another. The slowest, `block-dangerous-git.sh`, takes
  38 ms. That is small next to one model turn.
- **Fragility.** Globs such as `powershell.exe*Stop-Process*obs*` are brittle
  in principle. But no friction-log entry or ticket records a rule or hook
  that let a bad command through or blocked a good one.

A rewrite into one engine would touch every guard and its tests in order to
fix a cost that hasn't shown up.

Revisit when a rule or hook is seen misfiring, or when hook time shows up in
a measured session.

## Prior requests

- #2847 — "Evaluate unifying hooks and settings.json globs into one Rust AST policy engine (flow-guard)" (closed 2026-12-15, Chris)
