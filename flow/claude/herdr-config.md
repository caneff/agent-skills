# Herdr configuration (read before changing or debugging herdr itself)

Split out of `OPERATIONS.md` § Dispatch.

- Worktree path: `[worktrees]` `directory = ".claude/worktrees"` in
  `~/.config/herdr/config.toml`, so a worktree opened through herdr lands at
  `<repo>/.claude/worktrees/<branch-slug>`, where `merge-cleanup` looks.
- `herdr-reviewr` is linked; the `herdr-push` plugin (`herdr.push`, feeds
  `herdr-remote`'s mobile approval relay) is installed pinned at `f4fdb06`
  (2026-09-13, #726) but inert: it exits unless `HERDR_RELAY` is set in its
  `.env`, and no relay is stood up. Reinstalling or updating it needs my own
  hands (`--ref <sha> --yes`), since the auto-mode classifier denies it as
  untrusted code integration.
- **The herdr `claude` integration stays installed** (`herdr integration
  status` shows `claude: current`). Screen detection gives idle/working/blocked
  for free, but not the session id: its SessionStart hook
  (`~/.claude/hooks/herdr-agent-state.sh`) is what reports each pane's Claude
  sessionId as `agent_session.value`, and `merge-cleanup`'s live-session guard
  matches a worker's own session against that value — without it, cleanup
  refuses an idle worker (#745). Never uninstall it; if a herdr update drops
  it, `herdr integration install claude` needs my own hands (the classifier
  denies it as self-modification). Ruled 2026-09-13, #725.
- **herdr's host is Zed's integrated terminal** (Windows Zed over its WSL
  remote, ruled 2026-09-17), in the same window as the file viewer
  (`zed <path>:<line>`, see `VISUAL-INSPECTION.md`). Prefix keys, sidebar clicks, Shift+Enter, Wispr
  Flow dictation and Ctrl+V image paste into Claude Code were all checked working on Zed
  1.20.2. Image paste needs a live `WSL_INTEROP` in the Claude process itself:
  `wsl-interop-repoint.sh` fixes shells, Bash tool calls and each `claude`
  launch from a pane shell, not a Claude already running on a dead socket,
  whose clipboard then reads empty.
  The fix that needs no restart is in `VISUAL-INSPECTION.md` § Getting a
  pasted image to an agent as a file; until it is applied the controller
  reads the clipboard. herdr takes one client at a time — attaching from
  another terminal drops the current one; the server and panes keep
  running, so re-running `herdr` is the whole recovery.
- **Zed's terminal attaches herdr by itself.** The hook is in `~/.bashrc`:
  `ZED_TERM` is set only in a Zed terminal, so an interactive login shell there runs `herdr && exit`. It is
  guarded on `HERDR_PANE_ID` (unset only outside a herdr pane -- without it
  the shells herdr starts in its own panes re-attach forever), on `$-`
  containing `i` (never an agent Bash tool), and on `HERDR_NO_AUTOATTACH=1`,
  which gets you a plain shell in Zed when you want one. `herdr && exit`
  rather than `exec`, so a failed attach leaves the error on a live shell.
  Only the first terminal attaches: with a client already attached
  (`pgrep -u "$USER" -fx herdr`), a new Zed terminal stays a plain shell, and
  typing `herdr` there takes over. Why: a bare `herdr` kills the attached
  client, so every new terminal replaced the old one and Zed seemed unable to
  open a second (Chris, 2026-11-03).
  Zed's own `terminal.shell` setting is **not** the mechanism: it is ignored
  over the WSL remote, both in the Windows `settings.json` and in a project
  `.zed/settings.json` (checked 2026-09-20 on Zed 1.20.2 -- terminals still
  came up `/bin/bash -l`). `~/.bashrc` is in no git repo; the backup from
  this change is `~/.bashrc.bak-20260920-001302`.
- **Toast clicks follow the host.** `[ui.toast] delivery = "system"` calls
  `~/.local/bin/notify-send`, a shim that raises a Windows toast whose click
  runs `herdrfocus:<pane>` → `herdr-focus.vbs` → `herdr-focus-pick.ps1`
  (raises the host window by owning process) → `herdr-focus-latest` (focuses
  the pane). The picker's host list is `Zed,wezterm-gui,WindowsTerminal,Code`,
  first match wins; a host missing from it means a click raises nothing.
  The five live in `flow/bin/`; `flow/bin/herdr-toast-install` (run from the
  primary checkout) links them into `~/.local/bin` and points the
  `herdrfocus` registry handler at `flow/bin`. Windows cannot follow a WSL
  symlink over `\\wsl.localhost`, so the `.vbs` and `.ps1` are addressed by
  their `flow/bin` path, never the `~/.local/bin` link. Test with
  `HERDR_TOAST_PANE=<pane id> notify-send "t" "b"` from a different
  workspace — a toast for the already-focused pane looks like a no-op.
- **Fallback host: WezTerm nightly**, installed and configured
  (`C:\Users\canef\.wezterm.lua`). There Wispr pastes with Ctrl+V, so
  `CTRL+v`, `SHIFT+Insert` and a bare right click are bound to
  `PasteFrom 'Clipboard'`, and image paste is Alt+V (forwards the raw
  Ctrl+V). VS Code's terminal is retired as a host: it stopped delivering
  sidebar clicks, cause never found. The WezTerm install route, the paste
  probe, and the VS Code Shift+Insert diagnosis (2026-09-14) are in
  `docs/research/herdr-host-terminal-and-editor.md`.
