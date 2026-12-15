# Packaging agent-skills as a Python package and porting the Bash runners

The repo stays `package = false`, and its scripts keep their `sys.path`
inserts. `tests/all.sh` and `flow/bin/job-run` stay in Bash.

## Why this is out of scope

The case for the change came from a Gemini fresh-eyes review on 2026-12-15.
It said the path inserts force import-graph workarounds and that the Bash
runners keep breaking on quoting, `set -e` and `ETXTBSY`. Measured on
2026-12-15:

- **Path inserts.** There are 401 `sys.path.insert` lines across 288 Python
  files. That is widespread, but no friction-log entry or commit records a
  `ModuleNotFoundError` or a shadowed import caused by one. The include-closure
  reader already follows the inserts
  (`implement-spec/references/closure.md`, #2000), so suite selection is
  right.
- **Bash runners.** Since 2026-11-15, `tests/all.sh` has had 9 commits, one
  of them fix-like, and `flow/bin/job-run` has had 9, none fix-like. No
  commit mentions quoting, `set -e` or `ETXTBSY`, and the friction log has
  no `ETXTBSY` entry.
- **The cost of packaging.** Each skill runs from its own directory,
  symlinked into `~/.claude/skills`, and some are vendored. An installed
  package would add an install step that every skill depends on, and the
  change would touch all 288 files.

Revisit when an import failure is traced to a path insert, or when a bug of
the same kind recurs in `all.sh` or `job-run`.

## Prior requests

- #2848 — "Evaluate packaging Python properly (agent_skills.*) and retiring giant Bash runners" (closed 2026-12-15, Chris)
