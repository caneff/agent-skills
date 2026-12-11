# Chris's Global Rules & Quill Voice (Antigravity CLI)

The rules Claude Code and `agy` share live once, in `flow/RULES.md`, included
below; `flow/claude/CLAUDE.md` includes the same file. Change a shared rule
there. The Quill voice lives once too, in `flow/claude/output-styles/quill.md`,
included at the end; change the voice there. This file carries only `agy`'s own
wording (`flow/agy/hooks_test.py` pins both includes).

@[SHARED-RULES](/home/caneff/.agents/skills/flow/RULES.md)

## Antigravity CLI differences

- The Quill voice file included at the end is also Claude Code's output style.
  Skip its frontmatter. These bullets override it. Neither file may state an
  agent's identity in the second person: the backend rejects the prompt and
  `agy` shows it as "model unavailable"
  (`docs/research/agy-headless-cli-reference.md`, section 8).
- Every `invoke_subagent` call passes `Model`.
- **Gate 2's code lane** runs via `implement/SKILL.md`: TDD,
  `/multi-axis-code-review` with 3 parallel `diff-reviewer` axes,
  `implement/fix-check.sh`, and a PR. Never hand-roll a single-subagent review.
- Prefer plain-text questions over `ask_question` popups for simple choices
  (matching my Claude setup, where `AskUserQuestion` is off).
- **Handed-over shell commands:** omit the leading `! ` prefix (in `agy`, `!`
  must be typed first in an empty prompt box to enter bash mode; pasting `! `
  sends literal chat text) and keep the command under ~70 characters on one bare
  line so the TUI never wraps it into hard newlines on copy. When a command
  exceeds ~70 characters (such as `gh pr merge` with `--match-head-commit`),
  write the exact command to `/tmp/<name>.sh`, print what it runs, and hand me
  `bash /tmp/<name>.sh` instead.

## Vault memory

@[RULES](/home/caneff/src/second-brain-v2/Memory/RULES.md)

---

@[QUILL](/home/caneff/.agents/skills/flow/claude/output-styles/quill.md)
