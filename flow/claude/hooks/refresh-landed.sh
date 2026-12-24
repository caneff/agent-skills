#!/usr/bin/env bash
# PostToolUse(Bash) hook: refresh the landed review page after a push.
#
# Contract: read the Bash tool-call JSON on stdin; if the command pushed
# anything, regenerate the landed page in the background. Otherwise do
# nothing. Always exit 0 — never block the turn.

set -u

# Resolve generate.py relative to this hook's real location (a symlink to it
# still resolves, so follow it first) rather than hard-coding a path:
# repo_root/landed/generate.py, where repo_root is three levels up from
# flow/claude/hooks.
hook_path="$(readlink -f "$0")"
repo_root="$(cd "$(dirname "$hook_path")/../../.." && pwd)"

# The command that just ran (empty string if absent / jq missing).
cmd="$(jq -r '.tool_input.command // ""' 2>/dev/null)"

# Bail unless this ran a `git push`: the git guard's own `push_re` (#3091), so
# `git stash push` and `pushd` start no regeneration (R6).
# command-scan-lib.sh is the one definition; without it, any `push` counts.
# shellcheck source=command-scan-lib.sh
if . "$(dirname "$hook_path")/command-scan-lib.sh" 2>/dev/null; then
  [[ "$cmd" =~ $push_re ]] || exit 0
else
  case "$cmd" in
    *push*) ;;
    *) exit 0 ;;
  esac
fi

# Any push: refresh the landed review page in the background (~1s, 0 tokens).
# A crash lands in ~/.claude/refresh-landed.log, not /dev/null.
log="$HOME/.claude/refresh-landed.log"
mkdir -p "${log%/*}" 2>/dev/null
python3 "$repo_root/landed/generate.py" >/dev/null 2>>"$log" &

exit 0
