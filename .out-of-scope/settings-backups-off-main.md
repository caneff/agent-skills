# Moving the settings auto-backups off main

The `chore(flow): auto-backup live settings` commits from
`flow/backup-sync.sh --commit` stay on `main`. They don't move to a dotfiles
repo or an orphan branch.

## Why this is out of scope

A Gemini fresh-eyes review on 2026-12-15 said these commits flood `main`'s
history. Measured on 2026-12-15, they are 14 of 416 commits since
2026-12-01 (3%), and 108 in all.

The backups also can't move away cheaply. `install.sh` symlinks
`claude/settings.json` from this repo, so a write by the harness lands in the
repo whatever happens to the backups. Moving them would mean breaking that
link or adding a second sync step. `backup-sync.sh` already checks each
snapshot before committing it (#2004, #2633), and that safety would have to
come along.

Revisit if the backup commits become a large share of `main`'s log, or if
they cause trouble with merges or bisects.

## Prior requests

- #2849 — "Evaluate decoupling production ledger code from docs/research/ and moving settings backups off main" (2026-12-15, Chris: backup half rejected; the ledger move stays on #2849)
