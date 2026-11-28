#!/usr/bin/env bash
# settings-hook-drops: name each hook `command` HEAD's claude/settings.json has
# and the working copy lost (#2004). 2026-10-04 a SessionStart
# backup-sync --commit committed the loss of the whole Stop entry unreviewed.
# Why a separate script: backup-sync.sh refuses the commit with it, and
# install-check.sh re-reports the drop at every session start, because the
# backup hook's own output is discarded.
# Usage: settings-hook-drops.sh <flow dir>
# Exit 0: nothing dropped, or there is no baseline: <flow dir> is not in a git
#         work tree, the repo has no commit yet, or HEAD holds no settings.json.
# Exit 1: prints one "dropped hook: <command>" line per drop.
# Exit 2: git cannot answer, or either side is not exactly one JSON object:
#         prints "unreadable: <why>". An unreadable side is never read as
#         "nothing dropped".
set -uo pipefail
flow="$(cd "${1:?usage: settings-hook-drops.sh <flow dir>}" 2>/dev/null && pwd)" ||
  { echo "unreadable: no such dir $1"; exit 2; }
# Exactly one object: jq alone reads a file of several documents as their union.
cmds='if length == 1 and (.[0] | type) == "object"
      then .[0] | [.hooks | .. | objects | select(has("command")) | .command] | .[]
      else error("not one JSON object") end'
git -C "$flow" rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 0
git -C "$flow" rev-parse --verify --quiet HEAD >/dev/null 2>&1 || exit 0
tree=$(git -C "$flow" ls-tree --name-only HEAD -- ./claude/settings.json 2>/dev/null) ||
  { echo "unreadable: git cannot read HEAD in $flow"; exit 2; }
[ -n "$tree" ] || exit 0
old=$(git -C "$flow" show HEAD:./claude/settings.json 2>/dev/null | jq -rs "$cmds" 2>/dev/null) ||
  { echo "unreadable: HEAD's claude/settings.json is not one valid JSON object"; exit 2; }
new=$(jq -rs "$cmds" "$flow/claude/settings.json" 2>/dev/null) ||
  { echo "unreadable: $flow/claude/settings.json is missing or not one valid JSON object"; exit 2; }
dropped=$(comm -23 <(printf '%s\n' "$old" | sort -u) <(printf '%s\n' "$new" | sort -u) | grep -v '^$')
[ -z "$dropped" ] && exit 0
printf '%s\n' "$dropped" | sed 's/^/dropped hook: /'
exit 1
