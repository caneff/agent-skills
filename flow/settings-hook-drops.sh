#!/usr/bin/env bash
# settings-hook-drops — name each hook `command` that HEAD's claude/settings.json
# has and the working copy has lost (#2004). 2026-10-04 a SessionStart
# backup-sync --commit committed the loss of the whole Stop entry unreviewed.
# Usage: settings-hook-drops.sh [<flow dir>]   (default: this script's dir)
# Exit 0: nothing dropped, or HEAD holds no settings.json to compare against.
# Exit 1: prints one "dropped hook: <command>" line per drop.
# Exit 2: either side is unreadable or not JSON: prints "unreadable: <why>".
# An unreadable side is never read as "nothing dropped".
set -uo pipefail
flow="$(cd "${1:-$(dirname "${BASH_SOURCE[0]}")}" && pwd)" || { echo "unreadable: no such dir ${1:-}"; exit 2; }
cmds='[.hooks | .. | objects | select(has("command")) | .command] | .[]'
git -C "$flow" cat-file -e HEAD:./claude/settings.json 2>/dev/null || exit 0
old=$(git -C "$flow" show HEAD:./claude/settings.json 2>/dev/null | jq -r "$cmds" 2>/dev/null) ||
  { echo "unreadable: HEAD's claude/settings.json is not valid JSON"; exit 2; }
new=$(jq -r "$cmds" "$flow/claude/settings.json" 2>/dev/null) ||
  { echo "unreadable: $flow/claude/settings.json is missing or not valid JSON"; exit 2; }
dropped=$(comm -23 <(printf '%s\n' "$old" | sort -u) <(printf '%s\n' "$new" | sort -u) | grep -v '^$')
[ -z "$dropped" ] && exit 0
while IFS= read -r c; do echo "dropped hook: $c"; done <<< "$dropped"
exit 1
