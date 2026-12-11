# Claude Code `@` imports seen from a headless session (2026-12-11, #2411)

Asked, with every tool off (`claude -p --model haiku --tools ""`), to list the
instruction files whose contents its context showed:

- From a directory outside every repo, holding a `CLAUDE.md` whose only line
  imports a file outside that directory: the session listed `~/.claude/CLAUDE.md`
  and the vault `Memory/RULES.md` it imports, but neither the probe `CLAUDE.md`'s
  import nor its target. Claude Code asks approval before a project file's first
  import from outside the project, and `-p` cannot answer, so the import is skipped
  with no message.
- From `.scratch/claudeprobe/` inside a worktree, whose `CLAUDE.md` holds
  `@~/.agents/skills/.claude/worktrees/implement-2411/flow/RULES.md`: the session
  listed that `flow/RULES.md` and quoted its Gate 2 bullet in the worktree's wording,
  which no other loaded file carried.

So a `~/` import shows the file's text, and a user-level `~/.claude/CLAUDE.md`
import of a file outside `~/.claude` (the vault rules) shows without approval. A
probe of a project-level import must keep its target inside the project.

## The user-level `~/` form could not be measured before merge

Two probes tried to load a user-level `CLAUDE.md` holding the `~/` import. One set
`CLAUDE_CONFIG_DIR` to a scratch directory, the other set `HOME` to a scratch home
whose `.claude/CLAUDE.md` and `.agents/skills` linked into the worktree. Both
sessions reported no instruction file at all, not even lines written directly in
that `CLAUDE.md`, so neither says anything about the import. The cause is not
known.

So `flow/claude/CLAUDE.md` imports the shared rules as
`@/home/caneff/.agents/skills/flow/RULES.md`: a user-level import of an absolute
path outside `~/.claude`, the form the vault import has shown in every session.
`tests/check-always-on.py` maps `$HOME/.agents/skills/` into the checkout as it
maps `~/.agents/skills/`.
