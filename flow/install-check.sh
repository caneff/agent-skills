#!/usr/bin/env bash
# Check that the live ~/.claude matches this repo (#1224): settings.json is the
# link install.sh makes, every settings hook command is a repo path (#1942, not
# a ~/.claude/hooks link that waits on install.sh), every repo hook is
# registered in settings.json or named in hooks-manifest.sh as unregistered by
# design, and both carriers of the interop repoint are in place (#1625). Prints one line per problem and exits 1 on any;
# exit 0 means all of it holds.
# --quiet prints nothing when all of it holds (for a SessionStart hook).
# Usage: install-check.sh [--quiet] [--home <dir>] [--flow <dir>]
set -uo pipefail
flow="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
home="$HOME"
quiet=""
while [ $# -gt 0 ]; do
  case "$1" in
    --home) home="${2:?--home needs a dir}"; shift 2 ;;
    --flow) flow="${2:?--flow needs a dir}"; shift 2 ;;
    --quiet) quiet=1; shift ;;
    *) echo "usage: install-check.sh [--quiet] [--home <dir>] [--flow <dir>]" >&2; exit 2 ;;
  esac
done
# shellcheck source=hooks-manifest.sh
. "$flow/hooks-manifest.sh" || { echo "cannot read $flow/hooks-manifest.sh" >&2; exit 2; }
settings="$flow/claude/settings.json"
problems=0
problem() { echo "PROBLEM: $*"; problems=$((problems + 1)); }

# A link counts only when it resolves to the repo file; a plain file is the
# #1412 drift, where repo edits stopped reaching live sessions.
linked_to() {
  [ -L "$1" ] && [ "$(readlink -f "$1")" = "$(readlink -f "$2")" ]
}

live_settings="$home/.claude/settings.json"
if [ -L "$live_settings" ]; then
  linked_to "$live_settings" "$settings" ||
    problem "$live_settings is a link to $(readlink -f "$live_settings"), not $settings"
elif [ -e "$live_settings" ]; then
  problem "$live_settings is a regular file, not a link to $settings: repo edits never reach live sessions and live edits never reach the repo. Merge its live-only entries into the repo copy, then re-run install.sh"
else
  problem "$live_settings is missing: run flow/install.sh"
fi

# The interop repoint's two carriers (its header says what each reaches). The
# settings path is checked against the primary checkout, which the live link
# reads from any worktree; bash says nothing when BASH_ENV names no file.
repoint="$flow/bin/wsl-interop-repoint.sh"
[ -e "$repoint" ] || problem "$repoint does not exist"
grep -qxF "$(repoint_bashrc_line "$repoint")" "$home/.bashrc" 2>/dev/null ||
  problem "wsl-interop-repoint.sh is not sourced from $home/.bashrc, so a new herdr pane shell can start on a dead WSL_INTEROP (run flow/install.sh)"
primary=$(git -C "$flow" worktree list --porcelain 2>/dev/null | sed -n '1s/^worktree //p')
want_bash_env="${primary:-${flow%/flow}}/flow/bin/wsl-interop-repoint.sh"
bash_env=$(jq -r '.env.BASH_ENV // empty' "$settings") ||
  { echo "cannot read env.BASH_ENV from $settings" >&2; exit 2; }
[ "$bash_env" = "$want_bash_env" ] ||
  problem "$settings has env.BASH_ENV [$bash_env], not $want_bash_env, so a Claude Code Bash call can start on a dead WSL_INTEROP"

# A hook entry the working settings.json lost since HEAD (#2004): backup-sync
# --commit leaves such a file uncommitted and its own output is discarded, so
# this check, run at every session start, is what shows the drop to a human.
# It repeats until the drop is restored or committed by hand.
drops=$(bash "$(dirname "${BASH_SOURCE[0]}")/settings-hook-drops.sh" "$flow" 2>&1); rc=$?
if [ "$rc" != 0 ]; then
  while IFS= read -r line; do problem "$settings: $line (restore it, or commit the change by hand)"; done <<< "$drops"
fi

# A misplaced autoMode block or a list missing "$defaults" is silent damage.
lint_out=$(bash "$(dirname "${BASH_SOURCE[0]}")/settings-lint.sh" "$settings") || {
  while IFS= read -r line; do problem "${line#PROBLEM: }"; done <<< "$lint_out"
}

# Only the `hooks` block counts as registration: a path in `statusLine` or an
# `env` value is not a hook.
commands=$(jq -r '[.hooks | .. | objects | select(has("command")) | .command] | .[]' "$settings") ||
  { echo "cannot read hook commands from $settings" >&2; exit 2; }
in_array() { local x=$1; shift; for e in "$@"; do [ "$e" = "$x" ] && return 0; done; return 1; }
# A name in either list that no longer names a file is stale, so a rename
# cannot leave an exemption pointing at nothing.
for h in "${UNREGISTERED_BY_DESIGN[@]}" "${SOURCED_LIBS[@]}"; do
  [ -e "$flow/claude/hooks/$h" ] || problem "$h is named in hooks-manifest.sh but $flow/claude/hooks/$h does not exist"
done
for path in "$flow"/claude/hooks/*.sh; do
  h=$(basename "$path")
  case "$h" in *.test.sh) continue ;; esac
  in_array "$h" "${SOURCED_LIBS[@]}" && continue
  # The name ends the path component: `a.sh.disabled` and `xa.sh` are not `a.sh`.
  line=$(printf '%s\n' "$commands" | grep -E "/${h//./\\.}([[:space:]'\"]|\$)" | head -n1)
  if [ -z "$line" ]; then
    in_array "$h" "${UNREGISTERED_BY_DESIGN[@]}" ||
      problem "$h is not registered in $settings and is not listed in UNREGISTERED_BY_DESIGN"
  fi
done
# A hook is called by its repo path (#1942): a command naming a script under a
# `.claude/hooks/` directory is live only after a manual install.sh link, which
# is how #1907 broke every Stop. Only EXTERNAL_HOOKS may live there.
while IFS= read -r c; do
  [[ "$c" == *"/.claude/hooks/"* ]] || continue
  h=$(printf '%s' "$c" | grep -oE '/\.claude/hooks/[^[:space:]'"'"'"]+' | head -n1)
  h=${h##*/}
  in_array "$h" "${EXTERNAL_HOOKS[@]}" ||
    problem "$h is called through ~/.claude/hooks in $settings: call a repo hook as bash $flow/claude/hooks/$h so it is live exactly when its entry is; a script outside this repo goes in EXTERNAL_HOOKS (hooks-manifest.sh)"
done <<< "$commands"

if [ "$problems" = 0 ]; then
  [ -n "$quiet" ] || echo "install check: ok"
  exit 0
fi
exit 1
