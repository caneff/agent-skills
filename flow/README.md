# flow — the local tooling the dev flow depends on

The scripts, hooks, and Claude config that the plan→build→ship flow runs on live
outside any repo, at `~/.local/bin` and `~/.claude`. If this machine died, they
would be gone. This directory is their backup: the repo holds the canonical
copy, `install.sh` symlinks the live locations back to it, and from then on
every commit here is a backup.

## What's here

| Repo path | Live location | What it is |
|---|---|---|
| `bin/issue-counts` | `~/.local/bin/issue-counts` | Open-issue counts per wayfinder group for the current repo |
| `bin/repo-hygiene` | `~/.local/bin/repo-hygiene` | What a repo's tracker and checkout have left lying around: dirty worktrees with no PR, stale branches, stale or conflicting open PRs, red scheduled runs, unlabelled and unread bot tickets, big ignored folders, and the owner's public repos where a non-collaborator can open a PR (#2627). Lists, never deletes; a check that cannot run says so and exits 3 (#2013) |
| `bin/automode-entry` | `~/.local/bin/automode-entry` | Add, edit or remove autoMode entries in `claude/settings.json` in place, then commit and push (`add`, or `open` then `apply`) |
| `bin/wsl-interop-repoint.sh` | not linked: `env.BASH_ENV` in `claude/settings.json` and a line in `~/.bashrc` source it | Moves a dead `WSL_INTEROP` to a socket reaching a user session in each new shell, and again at each `claude` launch through a `claude` function (#1625); defines `rg` so a bare call on a socket stdin searches the current directory (#2377) |
| `bin/windows-session-exec` | not linked: an MCP server entry in `~/.claude.json` names it as its command | Runs a Windows MCP server on a socket reaching a user session, even when it inherits a live session-0 one (#1625, #2201) |
| `bin/nvbroadcast-mcp-wait` | not linked: the `nvidia-broadcast` entry in `~/.claude.json`, under the `/home/caneff/src/twitch-rules-scroller` project, names it | Waits, up to a cap, for NVIDIA Broadcast's port on the Windows side, then execs its MCP server, so a post-boot resume does not fail it for the session's life (#2359) |
| `bin/mcp-exit-log` | not linked: the `windows-mcp` registration in `~/.claude.json` runs it (`computer-use/SKILL.md`) | Runs a stdio MCP server and appends how it ended to `~/.cache/mcp-exit/<name>.log` (#2349) |
| `RULES.md` | not linked: `claude/CLAUDE.md` and `agy/rules/AGENTS.md` import it in place | The global rules both harnesses share (hard rules, the two gates); each harness file adds only its own tools' wording (#2411) |
| `harness_cost.py` | not linked: run from the checkout | What each hook, gate suite and audit cost over a date window: refusals by reason, commits, friction entries, audit runs and ticket outcomes (#2853). Read-only |
| `claude/CLAUDE.md` | `~/.claude/CLAUDE.md` | Claude Code's global instructions: imports `RULES.md`, then Claude-only wording and the vault rules |
| `claude/settings.json` | `~/.claude/settings.json` | Harness config: hooks, permissions |
| `claude/settings.local.json` | `~/.claude/settings.local.json` | Machine-local overrides |
| `claude/output-styles/quill.md` | `~/.claude/output-styles/quill.md` | The Quill output style |
| `mods/*` | loaded in place via `CLAUDE_CODE_PLUGIN_DIRS` (`settings.json` `env`) and `--plugin-dir` (`implement-dispatch`) | Claude Code mods (hooks plugins), tested by `tests/all.sh` through `claude plugin test` |
| `claude/hooks/*` | called in place by `settings.json` (no link) | git guardrail, landed-refresh hooks |
| `agy/` | `~/.gemini/config/plugins/chris-flow` | Antigravity CLI (`agy`) plugin: global rules + Quill voice (`rules/AGENTS.md`), `diff-reviewer` subagent (`agents/diff-reviewer.md`), and hook adapters (`hooks.json`, `hooks/*.py`) reusing `claude/hooks/*` |

`~/.claude/skills` is already this repo, so it isn't duplicated here.

## Copy-only backups (not symlinked)

A repo symlink won't hold these: VS Code's settings live on the Windows side of
WSL, and `agy` replaces a symlinked `settings.json` with a regular file when it
writes. So they're plain snapshots, and `install.sh` only runs
`backup-sync.sh --restore` over them (below).

| Repo path | Live location | What it is |
|---|---|---|
| `vscode/settings.json` | `/mnt/c/Users/<you>/AppData/Roaming/Code/User/settings.json` | Windows VS Code user settings (incl. GitHub-issue queries) |
| `agy/settings.json` | `~/.gemini/antigravity-cli/settings.json` | `agy` settings and persisted permission grants; a repo edit does not reach `agy` by itself |

`backup-sync.sh` walks a manifest of these repo↔live pairs (one line per file,
top of the script):

- `backup-sync.sh` — refresh the repo copies from the live files.
- `backup-sync.sh --commit` — refresh, then commit any that changed and push
  main. A SessionStart hook runs this, so the snapshots stay fresh on their own.
  The hook returns once the copy is done: the suites, the commit and the push
  run in one detached background process (#3204), one at a time. It pushes only
  when the checkout is on main, and a rejected push warns rather than failing:
  fix that drift by hand with `git pull --rebase`.
- `backup-sync.sh --restore` — write the repo copies back onto a machine
  (`agy`'s only where it has none).

The `--commit` path is scoped to the manifest paths, so it never sweeps an
unrelated edit into its commit. It copies each file **whole**, so keep secrets
out of the listed files.

Two refusals, each a line starting `NOT ` in the SessionStart output. The
background run saves what it refuses, and the next `--commit` prints it, until
the file commits or no longer differs; a run that died is printed the same way:

- **A failing or missing suite** keeps the file it reads out of the commit
  (`SUITES` in the script; `settings.json`'s take about 40 s, and they run only
  when that file has something to commit). They start without any variable the
  `env` block of `claude/settings.json` names (`settings-env-names.sh`, which
  `tests/all.sh` uses too); a block that cannot be read refuses the commit.
- **A repo copy changed since the last backup** is not overwritten by the live
  file, nor committed. Copy the right one over the other to resume.

## Unattended cron jobs

`cron-check.sh` (a SessionStart hook) prints one line per failed cron job
(#1424); its header says what counts as failed. It reads `crontab -l`, and a
line is a job only when it is in this form:

```
<schedule> <abs path>/job-run --name cron-<tag> --memory 4G -- <cmd>  # job:<tag> every:<n><m|h|d|w>
```

A cron job runs under a memory cap like any other. A launch refused for memory
writes no record, so it leaves the previous one in place and shows only as
staleness, after twice the job's `every:` interval (#2903).

## Restore on a fresh machine

```sh
git clone <agent-skills>  ~/.agents/skills   # or wherever it lives
~/.agents/skills/flow/install.sh
```

`install-check.sh` (run at the end of `install.sh`, and on its own) verifies the
result: `~/.claude/settings.json` is the link to `claude/settings.json` and
fails loudly when it is a plain file, every hook command in `settings.json`
is a repo path (#1942), every repo hook is registered in `settings.json` or
named in `UNREGISTERED_BY_DESIGN`, `env.BASH_ENV` and the `~/.bashrc` line
both source `bin/wsl-interop-repoint.sh`, `claude` in an interactive shell is
that script's repointing function, and every MCP server in `~/.claude.json`
that starts a Windows program does so through `bin/windows-session-exec`
(#1625).

`install.sh` is idempotent and moves any existing real file aside to
`<file>.pre-flow` before linking, so nothing is overwritten silently. It also
appends that line to `~/.bashrc`, once, keeping the first version as
`~/.bashrc.pre-wsl-interop`.

It also keeps the GNOME keyring from popping a dialog under WSLg (#3040): it
masks `gnome-keyring-daemon.service` and `.socket`, and writes user D-Bus
overrides with `Exec=/bin/false` for `org.freedesktop.secrets` and
`org.gnome.keyring` in `~/.local/share/dbus-1/services/`. To undo, remove those
two files and run `systemctl --user unmask gnome-keyring-daemon.service
gnome-keyring-daemon.socket`.

## Notes

- `CLAUDE.md` `@`-imports the second-brain vault (`~/src/second-brain-v2`),
  which is its own repo — back that up there, not here.
- `settings.local.json` is machine-local by convention; it's kept for disaster
  recovery, but review it before linking on a second machine.
- Output styles: `/output-style` is gone (v2.1.91+); the style is picked in
  `/config` and stored as `outputStyle` in settings.json. The menu shows the
  style file's frontmatter `name:`, not its filename — set that, then `/clear`
  so the new session loads it.
