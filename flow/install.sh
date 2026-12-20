#!/usr/bin/env bash
# Point the live flow-tooling locations at this repo, so the repo is the single
# source of truth and every commit backs them up. Run once on a fresh machine
# (after cloning agent-skills), or after adding a new file here.
#
# Idempotent: re-running is safe. A real file already at a destination is moved
# aside to <file>.pre-flow once, then replaced by the symlink — nothing is lost.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
link_refused=""

link() {
  local src="$here/$1" dest="$2"
  [ -e "$src" ] || { echo "missing in repo: $1" >&2; return 1; }
  mkdir -p "$(dirname "$dest")"
  if [ -L "$dest" ]; then
    rm "$dest"
  elif [ -e "$dest" ]; then
    # A second real file must not overwrite the first backup.
    if [ -e "$dest.pre-flow" ] || [ -L "$dest.pre-flow" ]; then
      # Not fatal: under `set -e` a return 1 would end the install here, and
      # everything after this file would never be linked.
      echo "refusing: $dest is a real file and $dest.pre-flow already exists; move one aside" >&2
      link_refused=1
      return 0
    fi
    mv "$dest" "$dest.pre-flow"
    echo "backed up existing $dest -> $dest.pre-flow"
  fi
  ln -s "$src" "$dest"
  echo "linked $dest -> $src"
}

link bin/issue-counts           "$HOME/.local/bin/issue-counts"
link bin/repo-hygiene           "$HOME/.local/bin/repo-hygiene"
link bin/automode-entry         "$HOME/.local/bin/automode-entry"
link bin/job-run                "$HOME/.local/bin/job-run"
link bin/drain                  "$HOME/.local/bin/drain"
link bin/backstop-nightly       "$HOME/.local/bin/backstop-nightly"
link claude/CLAUDE.md           "$HOME/.claude/CLAUDE.md"
# Symlinked, not copy-only: a probed harness write rewrote the live file
# through the link without breaking it (`claude plugin disable --scope user`);
# backup-sync.sh --commit still backs it up, straight off this link. That is
# the only write path probed. A `/config` change and an "always allow"
# permission write are unprobed: either may yet replace the link with a
# regular file.
link claude/settings.json       "$HOME/.claude/settings.json"
link claude/settings.local.json "$HOME/.claude/settings.local.json"
# Linked (#2449): a copy went stale, and backup-sync.sh --commit would write it
# back over the repo file. Probed 2026-12-12 with `claude -p`: an output style
# that is a symlink loads, from a project's .claude/output-styles and from
# ~/.claude/output-styles.
link claude/output-styles/quill.md "$HOME/.claude/output-styles/quill.md"
# A real directory moved aside inside plugins/ would still be scanned by agy
# and collide on plugin.json's "name": move it out of plugins/ first.
agy_plugin_dest="$HOME/.gemini/config/plugins/chris-flow"
if [ -e "$agy_plugin_dest" ] && [ ! -L "$agy_plugin_dest" ]; then
  if [ -e "$HOME/.gemini/config/chris-flow.pre-flow" ] || [ -L "$HOME/.gemini/config/chris-flow.pre-flow" ]; then
    echo "refusing: $agy_plugin_dest is a real path and $HOME/.gemini/config/chris-flow.pre-flow already exists; move one aside" >&2
    link_refused=1
  else
    mv "$agy_plugin_dest" "$HOME/.gemini/config/chris-flow.pre-flow"
    echo "backed up existing $agy_plugin_dest -> $HOME/.gemini/config/chris-flow.pre-flow"
    link agy "$agy_plugin_dest"
  fi
else
  link agy "$agy_plugin_dest"
fi
# shellcheck source=hooks-manifest.sh
. "$here/hooks-manifest.sh"
# Hooks are not linked: settings.json calls each by its repo path (#1942).
# Drop the links earlier installs made; a real file under that name is not ours.
for h in "${RETIRED_HOOK_LINKS[@]}"; do
  if [ -L "$HOME/.claude/hooks/$h" ]; then
    rm -f "$HOME/.claude/hooks/$h"
  fi
done
for a in "$here/claude/agents"/*.md; do
  # An empty dir leaves the literal glob, and `link` failing on it would abort
  # the install before backup-sync.sh ever runs.
  [ -e "$a" ] || continue
  link "claude/agents/$(basename "$a")" "$HOME/.claude/agents/$(basename "$a")"
done
# Path-scoped rules: a `paths:` rule in ~/.claude/rules/ fires in every repo,
# globbed against the session's cwd, and a per-file symlink loads
# (docs/research/2026-10-04-user-path-rules-probe.md).
for r in "$here/claude/rules"/*.md; do
  [ -e "$r" ] || continue
  link "claude/rules/$(basename "$r")" "$HOME/.claude/rules/$(basename "$r")"
done
# The interop repoint (#1625, its header says why): ~/.bashrc is in no repo, so
# this is its one install path. Written through `>>`, so a linked ~/.bashrc
# stays linked; the first edit keeps a copy of what it edited.
repoint_line=$(repoint_bashrc_line "$here/bin/wsl-interop-repoint.sh")
if ! grep -qxF "$repoint_line" "$HOME/.bashrc" 2>/dev/null; then
  if [ -e "$HOME/.bashrc" ] && [ ! -e "$HOME/.bashrc.pre-wsl-interop" ]; then
    cp -p "$HOME/.bashrc" "$HOME/.bashrc.pre-wsl-interop"
    echo "backed up $HOME/.bashrc -> $HOME/.bashrc.pre-wsl-interop"
  fi
  # A last line with no newline would swallow ours and break both.
  if [ -s "$HOME/.bashrc" ] && [ -n "$(tail -c1 "$HOME/.bashrc")" ]; then
    echo >> "$HOME/.bashrc"
  fi
  printf '%s\n' "$repoint_line" >> "$HOME/.bashrc"
  echo "added the interop repoint to $HOME/.bashrc"
fi

# The pre-push hook that ran tests/all.sh is retired: a push is not the gate,
# the merge is (its gate: the command AGENTS.md's `## End-to-end seam` section
# names), and the hook's own GIT_DIR leaked into the suite. Drop the symlink an
# earlier install left. Hooks are shared across worktrees, so resolve the common
# git dir rather than ".git".
git_common_dir="$(git -C "$here/.." rev-parse --path-format=absolute --git-common-dir)"
if [ -L "$git_common_dir/hooks/pre-push" ]; then
  rm -f "$git_common_dir/hooks/pre-push"
  echo "removed retired pre-push hook"
fi

# Lay down the copy-only backups (files a symlink can't hold): the Windows VS
# Code settings, and agy's settings.json, which is written only where none exists
# (backup-sync.sh SEED_ONLY).
bash "$here/backup-sync.sh" --restore

# herdr-toast-install links the toast scripts and registers the herdrfocus:
# handler (see its own header for what it refuses and why). Runs after every
# symlink and backup above, since it is the one step here that reaches outside
# the filesystem (the Windows registry) and is the most likely to fail on a
# given machine. Only its two by-design skips (a linked worktree, a path under
# /tmp) are swallowed — its third refusal (a real directory at a link
# destination) and every other failure are real problems on that machine, not
# a benign skip, so they are reported as failures: the rest of the install
# still runs, but install.sh exits nonzero at the end and names the toast step
# (toast_failed below), rather than exiting 0 as though nothing went wrong.
toast_failed=""
if ! toast_out=$(bash "$here/bin/herdr-toast-install" 2>&1); then
  if printf '%s\n' "$toast_out" | grep -qE '^refusing: .*(is under /tmp|is in a linked worktree)'; then
    printf '%s\n' "$toast_out"
    echo "herdr-toast-install skipped (see message above)"
  else
    printf '%s\n' "$toast_out" >&2
    echo "herdr-toast-install failed (not a by-design refusal) — see above" >&2
    toast_failed=1
  fi
fi

# implement-dispatch and merge-cleanup are Rust binaries: cargo install
# replaces each in place, rather than a symlink into the repo, and replaces
# the symlink an earlier install left for either. Runs last, after every
# symlink above is in place, so a missing cargo or a compile error never
# leaves the rest of the install half-done — the install is not gated on a
# toolchain. Never installs the test-only fake — lane-install.sh only names
# implement-dispatch and merge-cleanup.
mkdir -p "$HOME/.local/bin"
bash "$here/lane-install.sh"

# The nightly backstop: a user service and a timer in the shape of
# second-brain-v2's digest.timer. Persistent=true runs a night the machine
# slept through at the next boot. The repos it runs over are the one file
# flow/backstop-repos. Unit files are written fresh each run (nothing of the
# user's lives in them); systemctl failing — no user manager — is reported and
# fails the install at the end, since a timer that is not enabled never fires.
units_failed=""
unit_dir="$HOME/.config/systemd/user"
mkdir -p "$unit_dir"
cat > "$unit_dir/backstop.service" <<'UNIT'
[Unit]
Description=Nightly full seam run over the repos in flow/backstop-repos (#1595)

[Service]
Type=oneshot
# The listed repos' seams need cargo (~/.cargo/bin); node, npm, uv and gh
# (~/.local/bin); git and python3 (/usr/bin). systemd's user PATH has neither home dir.
# powershell.exe (WSL interop, which works under systemd) lives in the last
# directory; without it the repos' PowerShell tests skip in the nightly (#1800).
Environment=PATH=%h/.cargo/bin:%h/.local/bin:/usr/local/bin:/usr/bin:/bin:/mnt/c/Windows/System32/WindowsPowerShell/v1.0
ExecStart=%h/.local/bin/backstop-nightly
UNIT
cat > "$unit_dir/backstop.timer" <<'UNIT'
[Unit]
Description=Fire the nightly backstop just after midnight

[Timer]
OnCalendar=*-*-* 00:30:00
# Machine asleep at 00:30? Run on next boot instead of skipping the night.
Persistent=true

[Install]
WantedBy=timers.target
UNIT
echo "wrote $unit_dir/backstop.service and backstop.timer"
if ! { systemctl --user daemon-reload && systemctl --user enable --now backstop.timer; }; then
  echo "systemctl --user could not enable backstop.timer — the nightly backstop will not run" >&2
  units_failed=1
fi

# No Linux GUI in WSL (#3040): a headless Chromium without
# --password-store=basic asks D-Bus for a secret store, which activates
# gnome-keyring-daemon and its unlock dialog on the Windows desktop. Masking the
# units alone is not enough, since D-Bus falls back to the system service file's
# Exec= line, so a user override of each name fails it too. To undo, remove the
# two files and `systemctl --user unmask` the two units.
dbus_dir="$HOME/.local/share/dbus-1/services"
mkdir -p "$dbus_dir"
for name in org.freedesktop.secrets org.gnome.keyring; do
  cat > "$dbus_dir/$name.service" <<UNIT
[D-BUS Service]
# Written by agent-skills flow/install.sh (#3040). Remove this file to undo.
Name=$name
Exec=/bin/false
UNIT
done
echo "wrote the keyring D-Bus overrides in $dbus_dir"
if ! systemctl --user mask gnome-keyring-daemon.service gnome-keyring-daemon.socket; then
  echo "systemctl --user could not mask gnome-keyring-daemon — a headless browser can still pop the keyring dialog" >&2
  units_failed=1
fi

# The Gemini usage cache refresh (#2252): the units live in this repo and are
# linked, as the second-brain units are. ExecStart reads the primary checkout, so
# this belongs to the install run from there.
link systemd/gemini-usage-refresh.service "$unit_dir/gemini-usage-refresh.service"
link systemd/gemini-usage-refresh.timer   "$unit_dir/gemini-usage-refresh.timer"
if ! { systemctl --user daemon-reload && systemctl --user enable --now gemini-usage-refresh.timer; }; then
  echo "systemctl --user could not enable gemini-usage-refresh.timer — the status line's Gemini cell will stay '?'" >&2
  units_failed=1
fi

# The scheduled audit (#2429): hourly, and a no-op unless quota is left over.
link systemd/scheduled-audit.service "$unit_dir/scheduled-audit.service"
link systemd/scheduled-audit.timer   "$unit_dir/scheduled-audit.timer"
if ! { systemctl --user daemon-reload && systemctl --user enable --now scheduled-audit.timer; }; then
  echo "systemctl --user could not enable scheduled-audit.timer — no scheduled audit will run" >&2
  units_failed=1
fi

echo
echo "Done. The live flow tooling now points at this repo; commit to back it up."

status=0
if [ -n "$link_refused" ]; then
  echo "one or more files were left as they were (see \"refusing:\" above); the rest of the install ran" >&2
  status=1
fi

if ! bash "$here/install-check.sh"; then
  echo "install-check.sh found problems (see above); the install ran anyway" >&2
  status=1
fi

if [ -n "$units_failed" ]; then
  status=1
fi

if [ -n "$toast_failed" ]; then
  echo "herdr-toast-install failed for a non-refusal reason; the rest of the install ran anyway — see above" >&2
  status=1
fi
exit "$status"
