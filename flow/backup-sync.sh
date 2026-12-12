#!/usr/bin/env bash
# backup-sync — copy-only backups for files a repo symlink can't hold (the
# live file lives on the Windows side of WSL, or its writer replaces a link
# with a regular file). Walks a manifest of repo<->live pairs; one line per
# file.
#
#   backup-sync.sh            repo <- live   (refresh the snapshots)
#   backup-sync.sh --commit   repo <- live, then commit any that changed (hook use)
#   backup-sync.sh --restore  live <- repo   (write the snapshots onto this machine;
#                             a SEED_ONLY entry only where no live file exists)
#
# --commit stages the manifest paths plus claude/settings.json (symlinked by
# install.sh: a harness write lands straight in it, so it still needs committing
# even though nothing here copies it), and nothing else — it never sweeps an
# unrelated working-tree edit into its commit. It leaves settings.json out when
# that drops a hook entry (settings-hook-drops.sh, #2004). Never exits nonzero
# on a missing live file (a SessionStart hook must not break the session).
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# repo-relative path  ->  live path (first glob match wins). Add a line per file.
# Whole-file copies — keep secrets out of every listed file. Machine-local
# secrets belong in settings.local.json, which is symlinked (by install.sh)
# and never copied here.
declare -A COPIES=(
  ["vscode/settings.json"]="/mnt/c/Users/*/AppData/Roaming/Code/User/settings.json"
  ["claude/output-styles/quill.md"]="$HOME/.claude/output-styles/quill.md"
  ["agy/settings.json"]="$HOME/.gemini/antigravity-cli/settings.json"
)
# Entries --restore must never overwrite. agy writes its own grants and trusted
# folders into settings.json, and replaces a symlink there with a regular file
# (#2413). Each live path here is one literal path, not a glob.
declare -A SEED_ONLY=(["agy/settings.json"]=1)

mode=${1:-}
for rel in "${!COPIES[@]}"; do
  repo="$here/$rel"
  if [ "$mode" = --restore ] && [ -n "${SEED_ONLY[$rel]:-}" ]; then
    live=${COPIES[$rel]}
    # A dangling link is not "no live file": say so, and leave it.
    if [ -L "$live" ] && [ ! -e "$live" ]; then
      echo "skip $rel: $live is a dangling link, left alone" >&2
    elif [ ! -e "$live" ]; then
      # agy keeps the file private, so the seeded one is private too.
      mkdir -p "$(dirname "$live")" && (umask 077; cp "$repo" "$live") &&
        echo "restored $rel -> live"
    fi
    continue
  fi
  # The value is a deliberate glob.
  # shellcheck disable=SC2086
  live=$(ls ${COPIES[$rel]} 2>/dev/null | head -1)
  [ -n "$live" ] || { echo "skip $rel: no live file" >&2; continue; }
  if [ "$mode" = --restore ]; then
    mkdir -p "$(dirname "$live")"; cp "$repo" "$live" && echo "restored $rel -> live"
  else
    mkdir -p "$(dirname "$repo")"
    cmp -s "$live" "$repo" || { cp "$live" "$repo"; echo "backed up $rel <- live"; }
  fi
done

if [ "$mode" = --commit ]; then
  # claude/settings.json is symlinked, not copied: install.sh points
  # ~/.claude/settings.json straight at this file, so a harness write (a
  # plugin toggle, /config, "always allow") lands in it directly. Nothing
  # copies it, but it still has to reach main automatically, so --commit
  # stages it alongside the COPIES manifest even though only the manifest
  # entries were just synced above.
  rels=("${!COPIES[@]}" claude/settings.json)
  # Refuse a settings.json that drops a hook (#2004); unreadable counts too.
  drops=$(bash "$here/settings-hook-drops.sh" "$here" 2>&1) || {
    echo "NOT committed: claude/settings.json (restore it, or commit it by hand)"
    echo "$drops"
    rels=("${!COPIES[@]}")
  }
  git -C "$here" add -- "${rels[@]}" 2>/dev/null || true
  if ! git -C "$here" diff --cached --quiet -- "${rels[@]}" 2>/dev/null; then
    git -C "$here" commit -q -m "chore(flow): auto-backup live settings" -- "${rels[@]}"
    echo "committed backup snapshot"
    # A commit that never leaves the machine is not a backup, and it leaves main
    # ahead of origin, which is what makes the next push refuse to
    # fast-forward. Push only from main: the commit above went onto whatever
    # HEAD is, so pushing main from another branch would push the wrong thing.
    # A rejected push only warns. Rebasing the user's main from a
    # SessionStart hook is worse than leaving the drift visible.
    if [ "$(git -C "$here" symbolic-ref --quiet --short HEAD)" = main ]; then
      timeout 20 git -C "$here" push -q origin main ||
        echo "backup commit not pushed: it is on this machine only" >&2
    else
      echo "backup commit not pushed: HEAD is not main" >&2
    fi
  fi
fi
