---
name: skills-sync
description: Report and optionally repair drift between the two skill directories (~/.agents/skills canonical bodies, ~/.claude/skills symlinks), and report repo-local skills that shadow a global name.
disable-model-invocation: true
---

# skills-sync

Reconciles the hand-wired skill layout:

```
~/.agents/skills  canonical real bodies   <- what Claude loads
~/.claude/skills  symlinks -> ../../.agents/skills/<name>
```

## Run

```bash
~/.agents/skills/skills-sync/skills-sync.sh            # dry report
~/.agents/skills/skills-sync/skills-sync.sh --fix      # repair structural cases
~/.agents/skills/skills-sync/skills-sync.sh --self-test
```

`skills-sync.test.sh` wraps the self-test so the repo's `tests/all.sh` runs it.

A "body" = a directory containing `SKILL.md` or `.claude-plugin/plugin.json`.
Non-dir files (`.skill-lock.json`) and dot-dirs (`.system`, `.agents`) are
skipped. Matching is by directory name only.

## Report codes

| Code | Meaning | `--fix` |
|------|---------|---------|
| `NO_SYMLINK`   | agents body has no `~/.claude` symlink | creates the symlink |
| `NOT_SYMLINK`  | `~/.claude` entry is a real dir, not a symlink | moves body to agents, symlinks back (refuses if an agents body already exists) |
| `WRONG_TARGET` | symlink resolves but points at the wrong body | relinks |
| `BROKEN_LINK`  | symlink doesn't resolve to a body, but its canonical name (`~/.agents/skills/<n>`) is a healthy body, or there's no directory there at all | relinks if the canonical body is healthy, else removes the dead symlink |
| `NOT_A_BODY`   | symlink's canonical name is a directory but isn't a body (no marker file, or a dangling `plugin.json` symlink) | left untouched — relinking would never converge |
| `SHADOWS_GLOBAL` | a repo-local body under `~/src/*/{.claude,.agents}/skills` has a global skill's name (a link to the global body itself doesn't count) | left untouched — report only |

`--fix` creates symlinks, moves a stray `~/.claude` body into `~/.agents`, and
removes dangling `~/.claude` symlinks (ones whose body is gone). It never
deletes a real directory.

`skills-sync.sh --shadows-for <dir>` prints only the `SHADOWS_GLOBAL` lines of
the repo that contains `<dir>`. Both session-start checks use it with the
session's cwd: Claude Code through `flow/install-check.sh`, agy through
`flow/agy/hooks/session_start.py`. Each prints a `PROBLEM:` line per shadow.
Claude Code runs the global copy over a repo one
([docs](https://code.claude.com/docs/en/skills), "Resolve skills that share a
name"); agy's precedence is undocumented.

Override `AGENTS` / `CLAUDE` / `SRC_ROOT` env vars to point at other trees
(the self-test uses this). A `SRC_ROOT` that can't be read is reported on stderr
as `shadows not checked`.
